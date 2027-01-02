"""Spreadsheet tools: read a sheet, compare two rows, and mark what differs.

The job he asked for in his own words: "here are 2 rows in Excel, find the
differences and mark them yellow". Three small tools, because he says it three
ways:

  read_sheet        what a workbook holds: its sheets, their size, their first rows
  diff_rows         two rows he pasted into the chat, compared cell by cell
  mark_sheet_diff   two rows in a workbook compared, the differences filled
                    yellow in a copy saved beside the original

Two rules hold everywhere in this file:

  * nothing is written over the workbook it was given. The marked copy is a new
    file next to it, and the answer names that file;
  * a difference is reported only when the two cells really differ. A blank cell
    and an empty string are the same thing, 10 and 10.0 are the same number, and
    a formula is compared by the value Excel last saved for it.

Every path is resolved inside the user's home, the same as the file tools, so a
plan cannot reach a workbook it was not pointed at.
"""
from __future__ import annotations

import datetime as _dt
import re
import time
from pathlib import Path
from typing import Any, Mapping

from app.brain.contracts import Risk, ToolSpec
from app.core.file_tools import FileToolError, resolve_inside_home

EXCEL_SUFFIXES = (".xlsx", ".xlsm", ".xltx", ".xltm")
YELLOW_RGB = "FFFF00"
REPORTED_CELLS = 25
MAX_READ_ROWS = 60
MAX_READ_COLUMNS = 40


class SheetToolError(Exception):
    """A spreadsheet tool refused the job, with a reason a person can act on."""


# -- paths, workbooks, sheets -----------------------------------------------
def _workbook_path(raw: str) -> Path:
    """An Excel workbook inside the user's home, or a refusal that says why."""
    path = resolve_inside_home(raw)
    if not path.is_file():
        raise SheetToolError("%s is not a file." % (str(raw).strip() or "That path"))
    if path.suffix.lower() not in EXCEL_SUFFIXES:
        raise SheetToolError(
            "%s is not an Excel workbook. NOVA can compare and mark .xlsx and .xlsm "
            "files; paste the two rows into the chat and it will compare those instead."
            % path.name)
    return path


def _load(path: Path):
    """(values, writable) copies of one workbook.

    The values copy is what Excel last saved for each cell, which is what a person
    sees. The writable copy keeps formulas and formatting, and is the one that gets
    filled yellow.
    """
    try:
        from openpyxl import load_workbook
    except Exception as error:                                 # noqa: BLE001
        raise SheetToolError(
            "NOVA's Excel reader is not installed on this PC, so it cannot open the "
            "workbook (%s)." % type(error).__name__)
    keep_vba = path.suffix.lower() in (".xlsm", ".xltm")
    try:
        values = load_workbook(filename=str(path), data_only=True, keep_vba=keep_vba)
        writable = load_workbook(filename=str(path), data_only=False, keep_vba=keep_vba)
    except Exception as error:                                 # noqa: BLE001
        raise SheetToolError("NOVA could not open %s: %s" % (path.name, error))
    return values, writable


def _sheet_pair(values, writable, name: str):
    wanted = str(name or "").strip()
    if not wanted:
        return values.active, writable.active
    if wanted not in values.sheetnames:
        raise SheetToolError(
            "There is no sheet called %r. This workbook has: %s."
            % (wanted, ", ".join(values.sheetnames)))
    return values[wanted], writable[wanted]


def _cell_value(values_ws, writable_ws, row: int, column: int):
    """The value a person sees: Excel's saved result, else the formula itself."""
    cached = values_ws.cell(row=row, column=column).value
    if cached is not None:
        return cached
    return writable_ws.cell(row=row, column=column).value


def _row_number(raw: Any, sheet, label: str) -> int:
    match = re.search(r"\d+", str(raw if raw is not None else "").strip())
    if match is None:
        raise SheetToolError(
            "%s needs the row number it has in Excel, such as 4." % label)
    number = int(match.group(0))
    if number < 1:
        raise SheetToolError("Row numbers start at 1, so %d is not a row." % number)
    if number > max(1, int(sheet.max_row)):
        raise SheetToolError(
            "That sheet has %d row(s), so row %d does not exist."
            % (int(sheet.max_row), number))
    return number


# -- values ------------------------------------------------------------------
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
    text = _as_text(value).strip()
    if not text:
        return "empty"
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:57] + "..."


def _column_letter(number: int) -> str:
    letters = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _split_cells(raw: Any) -> list:
    """One pasted row, split into cells the way it was copied out of Excel."""
    if isinstance(raw, (list, tuple)):
        return ["" if item is None else str(item) for item in raw]
    text = str(raw if raw is not None else "")
    if not text.strip():
        raise SheetToolError("One of the two rows is empty, so there is nothing to compare.")
    if "\t" in text:
        cells = text.split("\t")
    elif "|" in text:
        cells = text.split("|")
        while cells and not cells[0].strip():
            cells.pop(0)
        while cells and not cells[-1].strip():
            cells.pop()
    elif "," in text:
        cells = text.split(",")
    elif re.search(r"\s{2,}", text.strip()):
        cells = re.split(r"\s{2,}", text.strip())
    else:
        cells = [text]
    return [cell.strip() for cell in cells]


def _differences(left_cells: list, right_cells: list) -> list:
    """Every position where the two rows differ, as (index, left, right)."""
    found = []
    for position in range(max(len(left_cells), len(right_cells))):
        left = left_cells[position] if position < len(left_cells) else None
        right = right_cells[position] if position < len(right_cells) else None
        if not _same(left, right):
            found.append((position + 1, left, right))
    return found


def _cell_list(diffs: list) -> str:
    parts = ["%s: %s vs %s" % (_column_letter(column), _shown(left), _shown(right))
             for column, left, right in diffs[:REPORTED_CELLS]]
    if len(diffs) > REPORTED_CELLS:
        parts.append("and %d more" % (len(diffs) - REPORTED_CELLS))
    return "; ".join(parts)


def _difference_sentence(label_a: str, label_b: str, diffs: list, total: int) -> str:
    if not diffs:
        return ("%s and %s are the same in all %d cell(s)."
                % (label_a, label_b, total))
    return ("%s and %s differ in %d of %d cell(s): %s."
            % (label_a, label_b, len(diffs), total, _cell_list(diffs)))


# -- handlers ----------------------------------------------------------------
def _read_sheet(path: str, sheet: str = "", rows: int = 15) -> str:
    book = _workbook_path(path)
    values, writable = _load(book)
    names = list(values.sheetnames)
    lines = ["%s has %d sheet(s): %s." % (book.name, len(names), ", ".join(names))]
    wanted = str(sheet or "").strip()
    for name in ([wanted] if wanted else [names[0]]):
        values_ws, writable_ws = _sheet_pair(values, writable, name)
        lines.append("Sheet %r: %d row(s), %d column(s)."
                     % (name, int(values_ws.max_row), int(values_ws.max_column)))
        last = min(int(values_ws.max_row), max(1, int(rows)))
        for row in range(1, last + 1):
            cells = []
            for column in range(1, min(int(values_ws.max_column), MAX_READ_COLUMNS) + 1):
                value = _cell_value(values_ws, writable_ws, row, column)
                if value is None:
                    continue
                cells.append("%s=%s" % (_column_letter(column), _shown(value)))
            lines.append("Row %d: %s" % (row, ", ".join(cells) if cells else "(empty)"))
        if int(values_ws.max_row) > last:
            lines.append("... %d more row(s)" % (int(values_ws.max_row) - last))
    return "\n".join(lines)


def _diff_rows(row_a: Any, row_b: Any,
               label_a: str = "Row 1", label_b: str = "Row 2") -> str:
    left = _split_cells(row_a)
    right = _split_cells(row_b)
    diffs = _differences(left, right)
    return _difference_sentence(label_a, label_b, diffs, max(len(left), len(right)))


def _yellow_fill():
    from openpyxl.styles import PatternFill

    return PatternFill(start_color=YELLOW_RGB, end_color=YELLOW_RGB, fill_type="solid")


def _is_yellow(cell) -> bool:
    fill = getattr(cell, "fill", None)
    if fill is None or getattr(fill, "patternType", None) != "solid":
        return False
    colour = getattr(fill, "fgColor", None)
    rgb = getattr(colour, "rgb", None)
    return isinstance(rgb, str) and rgb.upper().endswith(YELLOW_RGB)


def _marked_path(book: Path) -> Path:
    """A new file beside the original. Never the original itself."""
    candidate = book.with_name("%s (differences)%s" % (book.stem, book.suffix))
    if candidate.exists():
        stamp = time.strftime("%H%M%S")
        candidate = book.with_name(
            "%s (differences %s)%s" % (book.stem, stamp, book.suffix))
    return candidate


def _mark_sheet_diff(path: str, row_a: Any, row_b: Any, sheet: str = "") -> str:
    book = _workbook_path(path)
    values, writable = _load(book)
    values_ws, writable_ws = _sheet_pair(values, writable, sheet)
    first = _row_number(row_a, values_ws, "The first row")
    second = _row_number(row_b, values_ws, "The second row")
    if first == second:
        raise SheetToolError(
            "Both rows are row %d, so there is nothing to compare. Which two rows did "
            "you mean?" % first)
    columns = max(int(values_ws.max_column), int(writable_ws.max_column))
    diffs = []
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
    if not diffs:
        return ("Row %d and row %d of sheet %r in %s are the same in all %d cell(s). "
                "Nothing was written." % (first, second, sheet_name, book.name, columns))
    target = _marked_path(book)
    try:
        writable.save(str(target))
    except Exception as error:                                 # noqa: BLE001
        raise SheetToolError(
            "NOVA compared the rows but could not save the marked copy: %s. The "
            "original was not touched." % error)
    # Prove it wrote what it said it wrote, in the file that actually landed.
    marked = -1
    try:
        check = _load(target)[1]
        check_ws = check[sheet_name]
        marked = sum(1 for column in range(1, columns + 1)
                     for row in (first, second)
                     if _is_yellow(check_ws.cell(row=row, column=column)))
    except Exception:                                          # noqa: BLE001
        marked = -1
    expected = 2 * len(diffs)
    if marked == expected:
        proof = "checked %d yellow cell(s) in the saved copy" % marked
    elif marked < 0:
        proof = "the copy was saved, but NOVA could not reopen it to check"
    else:
        proof = ("the copy was saved, but the check found %d yellow cell(s) where %d "
                 "were expected" % (marked, expected))
    return ("Row %d and row %d of sheet %r in %s differ in %d of %d cell(s): %s. "
            "Marked yellow in %s (%s)."
            % (first, second, sheet_name, book.name, len(diffs), columns,
               _cell_list(diffs), target.name, proof))


# -- validation --------------------------------------------------------------
def _validate_read(args: Mapping[str, Any]) -> Mapping[str, Any]:
    path = str(args.get("path", "")).strip()
    resolve_inside_home(path)
    sheet = str(args.get("sheet", "") or "").strip()[:80]
    try:
        rows = int(args.get("rows", 15) or 15)
    except (TypeError, ValueError):
        rows = 15
    return {"path": path, "sheet": sheet,
            "rows": max(1, min(MAX_READ_ROWS, rows))}


def _validate_diff(args: Mapping[str, Any]) -> Mapping[str, Any]:
    row_a = args.get("row_a")
    row_b = args.get("row_b")
    for value, label in ((row_a, "row_a"), (row_b, "row_b")):
        if not isinstance(value, (str, list, tuple)) or not str(value).strip():
            raise SheetToolError("This needs both rows; %s is missing." % label)
    return {"row_a": row_a, "row_b": row_b,
            "label_a": str(args.get("label_a", "Row 1") or "Row 1")[:40],
            "label_b": str(args.get("label_b", "Row 2") or "Row 2")[:40]}


def _validate_mark(args: Mapping[str, Any]) -> Mapping[str, Any]:
    path = str(args.get("path", "")).strip()
    resolve_inside_home(path)
    if args.get("row_a") is None or args.get("row_b") is None:
        raise SheetToolError(
            "This needs the two row numbers in Excel, such as 4 and 9. NOVA will not "
            "guess which rows to compare.")
    return {"path": path, "row_a": args.get("row_a"), "row_b": args.get("row_b"),
            "sheet": str(args.get("sheet", "") or "").strip()[:80]}


SHEET_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="read_sheet",
        description=("Read an Excel workbook (.xlsx or .xlsm) inside the user's home: "
                     "its sheet names, how many rows and columns each has, and the "
                     "first rows of one sheet with their cell values. Use it first "
                     "when he talks about rows in a spreadsheet, so the rows that get "
                     "compared are the ones he meant."),
        risk=Risk.READ_ONLY,
        validate=_validate_read,
        handler=_read_sheet,
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "The workbook, for example Downloads/marks.xlsx"},
                "sheet": {"type": "string",
                          "description": "Sheet name; leave empty for the first sheet."},
                "rows": {"type": "integer",
                         "description": "How many rows to show (default 15, at most 60)."},
            },
            "required": ["path"],
        },
    ),
    ToolSpec(
        name="diff_rows",
        description=("Compare two rows of values the user gave you in the chat and say "
                     "which cells differ. A row pasted out of Excel is tab-separated; a "
                     "comma-separated row or a list of cells also works. Nothing is "
                     "written to disk."),
        risk=Risk.READ_ONLY,
        validate=_validate_diff,
        handler=_diff_rows,
        parameters={
            "type": "object",
            "properties": {
                "row_a": {"type": "string", "description": "The first row, as pasted."},
                "row_b": {"type": "string", "description": "The second row, as pasted."},
                "label_a": {"type": "string", "description": "What to call the first row."},
                "label_b": {"type": "string", "description": "What to call the second row."},
            },
            "required": ["row_a", "row_b"],
        },
    ),
    ToolSpec(
        name="mark_sheet_diff",
        description=("Compare two rows in an Excel workbook and fill every cell that "
                     "differs yellow, in a copy saved next to the original. The original "
                     "file is never changed. Use it when he asks to find the differences "
                     "between two rows and mark them."),
        risk=Risk.SENSITIVE,
        validate=_validate_mark,
        handler=_mark_sheet_diff,
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "The workbook, for example Downloads/marks.xlsx"},
                "row_a": {"type": "integer",
                          "description": "The first row number, as Excel shows it."},
                "row_b": {"type": "integer",
                          "description": "The second row number, as Excel shows it."},
                "sheet": {"type": "string",
                          "description": "Sheet name; leave empty for the first sheet."},
            },
            "required": ["path", "row_a", "row_b"],
        },
    ),
)


def register_sheet_tools(registry) -> None:
    for spec in SHEET_TOOLS:
        registry.register(spec)
