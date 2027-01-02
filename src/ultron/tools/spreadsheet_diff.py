"""Spreadsheet tools: read a sheet, and mark what differs between two rows.

The job behind "here are two rows in Excel, find the differences and mark them
yellow", as two tools:

``sheet_read``  what a workbook holds: its sheets, their size, and the first rows
``sheet_diff``  two rows compared, every cell that differs filled yellow in a
                copy saved beside the original

Two rules hold in both:

* nothing is written over the workbook it was given. The marked copy is a new
  file next to it, and the answer names that file;
* a difference is reported only when the two cells really differ. A blank cell
  and an empty string are the same thing, 10 and 10.0 are the same number, and a
  formula is compared by the value Excel last saved for it.
"""

from __future__ import annotations

import datetime as _dt
import re
import time
from pathlib import Path
from typing import Any, List, Optional

from ultron.core.registry import ToolRegistry
from ultron.core.types import ToolResult
from ultron.tools._paths import resolve_allowed_dirs
from ultron.tools._stubs import BaseTool, ToolSpec

EXCEL_SUFFIXES = (".xlsx", ".xlsm", ".xltx", ".xltm")
YELLOW_RGB = "FFFF00"
REPORTED_CELLS = 25
MAX_READ_ROWS = 60
MAX_READ_COLUMNS = 40


# -- values -----------------------------------------------------------------
def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, _dt.datetime):
        if value.time() == _dt.time(0, 0):
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, (_dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, float):
        text = ("%.10f" % value).rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def _same(left: Any, right: Any) -> bool:
    if left is None and right is None:
        return True
    if isinstance(left, str) and isinstance(right, str):
        return left.strip() == right.strip()
    if left is None or right is None:
        other = right if left is None else left
        return isinstance(other, str) and not other.strip()
    if _is_number(left) and _is_number(right):
        return abs(float(left) - float(right)) <= 1e-9
    return _as_text(left).strip() == _as_text(right).strip()


def _shown(value: Any) -> str:
    text = " ".join(_as_text(value).split())
    if not text:
        return "empty"
    return text if len(text) <= 60 else text[:57] + "..."


def _column_letter(number: int) -> str:
    letters = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_list(diffs: List[tuple]) -> str:
    parts = ["%s: %s vs %s" % (_column_letter(column), _shown(left), _shown(right))
             for column, left, right in diffs[:REPORTED_CELLS]]
    if len(diffs) > REPORTED_CELLS:
        parts.append("and %d more" % (len(diffs) - REPORTED_CELLS))
    return "; ".join(parts)


def _row_number(raw: Any, sheet: Any, label: str) -> int:
    match = re.search(r"\d+", str(raw if raw is not None else "").strip())
    if match is None:
        raise ValueError("%s needs the row number it has in Excel, such as 4."
                         % label)
    number = int(match.group(0))
    if number < 1:
        raise ValueError("Row numbers start at 1, so %d is not a row." % number)
    if number > max(1, int(sheet.max_row)):
        raise ValueError("That sheet has %d row(s), so row %d does not exist."
                         % (int(sheet.max_row), number))
    return number


def _cell_value(values_ws: Any, writable_ws: Any, row: int, column: int) -> Any:
    """The value a person sees: Excel's saved result, else the formula itself."""
    cached = values_ws.cell(row=row, column=column).value
    if cached is not None:
        return cached
    return writable_ws.cell(row=row, column=column).value


def _load(path: Path):
    """(values, writable) copies of one workbook.

    The values copy is what Excel last saved for each cell, which is what a
    person sees. The writable copy keeps formulas and formatting, and is the one
    that gets filled yellow.
    """
    from openpyxl import load_workbook

    keep_vba = path.suffix.lower() in (".xlsm", ".xltm")
    values = load_workbook(filename=str(path), data_only=True, keep_vba=keep_vba)
    writable = load_workbook(filename=str(path), data_only=False,
                             keep_vba=keep_vba)
    return values, writable


def _sheet_pair(values: Any, writable: Any, name: str):
    wanted = str(name or "").strip()
    if not wanted:
        return values.active, writable.active
    if wanted not in values.sheetnames:
        raise ValueError("There is no sheet called %r. This workbook has: %s."
                         % (wanted, ", ".join(values.sheetnames)))
    return values[wanted], writable[wanted]


def _yellow_fill() -> Any:
    from openpyxl.styles import PatternFill

    return PatternFill(start_color=YELLOW_RGB, end_color=YELLOW_RGB,
                       fill_type="solid")


def _is_yellow(cell: Any) -> bool:
    fill = getattr(cell, "fill", None)
    if fill is None or getattr(fill, "patternType", None) != "solid":
        return False
    rgb = getattr(getattr(fill, "fgColor", None), "rgb", None)
    return isinstance(rgb, str) and rgb.upper().endswith(YELLOW_RGB)


def _marked_path(book: Path) -> Path:
    """A new file beside the original. Never the original itself."""
    candidate = book.with_name("%s (differences)%s" % (book.stem, book.suffix))
    if candidate.exists():
        candidate = book.with_name("%s (differences %s)%s"
                                   % (book.stem, time.strftime("%H%M%S"),
                                      book.suffix))
    return candidate


class _SheetTool(BaseTool):
    """Shared path rules: an Excel workbook inside the allowed folders."""

    tool_id = "sheet"

    def __init__(self, allowed_dirs: Optional[List[str]] = None) -> None:
        self._allowed_dirs = [
            Path(d).expanduser().resolve()
            for d in resolve_allowed_dirs(allowed_dirs)
        ]

    def _is_path_allowed(self, path: Path) -> bool:
        if not self._allowed_dirs:
            return True
        resolved = path.resolve()
        return any(resolved == d or resolved.is_relative_to(d)
                   for d in self._allowed_dirs)

    def _workbook(self, raw: Any) -> Path:
        text = str(raw or "").strip()
        if not text:
            raise ValueError("No workbook path was given.")
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = Path.home() / path
        path = path.resolve()
        if not self._is_path_allowed(path):
            raise ValueError("%s is outside the folders NOVA may open." % text)
        if not path.is_file():
            raise ValueError("%s is not a file." % text)
        if path.suffix.lower() not in EXCEL_SUFFIXES:
            raise ValueError(
                "%s is not an Excel workbook. NOVA can compare and mark .xlsx and "
                ".xlsm files." % path.name)
        return path


@ToolRegistry.register("sheet_read")
class SheetReadTool(_SheetTool):
    """What a workbook holds, so the rows that get compared are the right ones."""

    tool_id = "sheet_read"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="sheet_read",
            description=(
                "Read an Excel workbook (.xlsx or .xlsm): its sheet names, how many "
                "rows and columns each has, and the first rows of one sheet with "
                "their cell values. Use it before comparing two rows so the rows "
                "that get compared are the ones he meant."),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string",
                             "description": "The workbook, such as Downloads/marks.xlsx"},
                    "sheet": {"type": "string",
                              "description": "Sheet name; empty means the first sheet."},
                    "rows": {"type": "integer",
                             "description": "Rows to show (default 15, at most 60)."},
                },
                "required": ["path"],
            },
            category="filesystem",
        )

    def execute(self, **params: Any) -> ToolResult:
        try:
            book = self._workbook(params.get("path"))
            values, writable = _load(book)
        except ImportError:
            return ToolResult(
                tool_name="sheet_read", success=False,
                content=("NOVA's Excel reader (openpyxl) is not installed on this "
                         "PC, so it cannot open the workbook."))
        except Exception as error:                             # noqa: BLE001
            return ToolResult(tool_name="sheet_read", content=str(error),
                              success=False)
        try:
            rows = max(1, min(MAX_READ_ROWS, int(params.get("rows") or 15)))
        except (TypeError, ValueError):
            rows = 15
        names = list(values.sheetnames)
        lines = ["%s has %d sheet(s): %s."
                 % (book.name, len(names), ", ".join(names))]
        wanted = str(params.get("sheet") or "").strip()
        try:
            for name in ([wanted] if wanted else [names[0]]):
                values_ws, writable_ws = _sheet_pair(values, writable, name)
                lines.append("Sheet %r: %d row(s), %d column(s)."
                             % (name, int(values_ws.max_row),
                                int(values_ws.max_column)))
                last = min(int(values_ws.max_row), rows)
                for row in range(1, last + 1):
                    cells = []
                    for column in range(
                            1, min(int(values_ws.max_column), MAX_READ_COLUMNS) + 1):
                        value = _cell_value(values_ws, writable_ws, row, column)
                        if value is None:
                            continue
                        cells.append("%s=%s"
                                     % (_column_letter(column), _shown(value)))
                    lines.append("Row %d: %s"
                                 % (row, ", ".join(cells) if cells else "(empty)"))
                if int(values_ws.max_row) > last:
                    lines.append("... %d more row(s)"
                                 % (int(values_ws.max_row) - last))
        except Exception as error:                             # noqa: BLE001
            return ToolResult(tool_name="sheet_read", content=str(error),
                              success=False)
        return ToolResult(tool_name="sheet_read", content="\n".join(lines))


@ToolRegistry.register("sheet_diff")
class SheetDiffTool(_SheetTool):
    """Two rows compared, and every cell that differs marked yellow."""

    tool_id = "sheet_diff"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="sheet_diff",
            description=(
                "Compare two rows in an Excel workbook and fill every cell that "
                "differs yellow, in a copy saved next to the original. The original "
                "file is never changed. Use it when he asks to find the differences "
                "between two rows and mark them."),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string",
                             "description": "The workbook, such as Downloads/marks.xlsx"},
                    "row_a": {"type": "integer",
                              "description": "The first row number, as Excel shows it."},
                    "row_b": {"type": "integer",
                              "description": "The second row number, as Excel shows it."},
                    "sheet": {"type": "string",
                              "description": "Sheet name; empty means the first sheet."},
                },
                "required": ["path", "row_a", "row_b"],
            },
            category="filesystem",
        )

    def execute(self, **params: Any) -> ToolResult:
        if params.get("row_a") is None or params.get("row_b") is None:
            return ToolResult(
                tool_name="sheet_diff", success=False,
                content=("This needs the two row numbers in Excel, such as 4 and 9. "
                         "NOVA will not guess which rows to compare."))
        try:
            book = self._workbook(params.get("path"))
            values, writable = _load(book)
        except ImportError:
            return ToolResult(
                tool_name="sheet_diff", success=False,
                content=("NOVA's Excel reader (openpyxl) is not installed on this "
                         "PC, so it cannot open the workbook."))
        except Exception as error:                             # noqa: BLE001
            return ToolResult(tool_name="sheet_diff", content=str(error),
                              success=False)
        try:
            values_ws, writable_ws = _sheet_pair(values, writable,
                                                 params.get("sheet") or "")
            first = _row_number(params.get("row_a"), values_ws, "The first row")
            second = _row_number(params.get("row_b"), values_ws, "The second row")
            if first == second:
                return ToolResult(
                    tool_name="sheet_diff", success=False,
                    content=("Both rows are row %d, so there is nothing to compare. "
                             "Which two rows did you mean?" % first))
            columns = max(int(values_ws.max_column), int(writable_ws.max_column))
            diffs: List[tuple] = []
            fill = _yellow_fill()
            for column in range(1, columns + 1):
                left = _cell_value(values_ws, writable_ws, first, column)
                right = _cell_value(values_ws, writable_ws, second, column)
                if _same(left, right):
                    continue
                diffs.append((column, left, right))
                writable_ws.cell(row=first, column=column).fill = fill
                writable_ws.cell(row=second, column=column).fill = fill
            sheet_name = writable_ws.title
        except Exception as error:                             # noqa: BLE001
            return ToolResult(tool_name="sheet_diff", content=str(error),
                              success=False)
        if not diffs:
            return ToolResult(
                tool_name="sheet_diff",
                content=("Row %d and row %d of sheet %r in %s are the same in all "
                         "%d cell(s). Nothing was written."
                         % (first, second, sheet_name, book.name, columns)))
        target = _marked_path(book)
        try:
            writable.save(str(target))
        except Exception as error:                             # noqa: BLE001
            return ToolResult(
                tool_name="sheet_diff", success=False,
                content=("NOVA compared the rows but could not save the marked copy: "
                         "%s. The original was not touched." % error))
        # Prove it wrote what it says it wrote, in the file that actually landed.
        marked = -1
        try:
            check = _load(target)[1]
            check_ws = check[sheet_name]
            marked = sum(1 for column in range(1, columns + 1)
                         for row in (first, second)
                         if _is_yellow(check_ws.cell(row=row, column=column)))
        except Exception:                                      # noqa: BLE001
            marked = -1
        expected = 2 * len(diffs)
        if marked == expected:
            proof = "checked %d yellow cell(s) in the saved copy" % marked
        elif marked < 0:
            proof = "the copy was saved, but NOVA could not reopen it to check"
        else:
            proof = ("the copy was saved, but the check found %d yellow cell(s) "
                     "where %d were expected" % (marked, expected))
        return ToolResult(
            tool_name="sheet_diff",
            content=("Row %d and row %d of sheet %r in %s differ in %d of %d "
                     "cell(s): %s. Marked yellow in %s (%s)."
                     % (first, second, sheet_name, book.name, len(diffs), columns,
                        _cell_list(diffs), target.name, proof)),
            metadata={"marked_file": str(target), "differences": len(diffs)})
