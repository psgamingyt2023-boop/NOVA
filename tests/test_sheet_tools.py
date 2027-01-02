"""The spreadsheet tools: two rows compared, and the differences marked yellow."""
import datetime

import pytest

from app.brain.contracts import Risk
from app.core import sheet_tools
from app.core.file_tools import FileToolError
from app.core.sheet_tools import SHEET_TOOLS, SheetToolError


def _spec(name):
    return next(item for item in SHEET_TOOLS if item.name == name)


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.file_tools.home_root", lambda: tmp_path)
    return tmp_path


def _workbook(home, name="marks.xlsx", rows=None, sheet="Marks"):
    from openpyxl import Workbook

    book = Workbook()
    worksheet = book.active
    worksheet.title = sheet
    for row in rows or []:
        worksheet.append(row)
    path = home / name
    book.save(path)
    return path


ROWS = [
    ["Name", "Class", "Marks", "Grade"],
    ["Aarav", "8B", 91, "A"],
    ["Diya", "8B", 84, "B"],
    ["Kabir", "8C", 84, "B"],
]


def test_every_sheet_tool_declares_a_risk_and_a_schema():
    for spec in SHEET_TOOLS:
        assert isinstance(spec.risk, Risk)
        assert spec.parameters["type"] == "object"


def test_read_sheet_lists_sheets_and_rows(home):
    path = _workbook(home, rows=ROWS)
    answer = _spec("read_sheet").handler(**{"path": str(path), "rows": 4})
    assert "marks.xlsx has 1 sheet(s): Marks." in answer
    assert "Row 1: A=Name, B=Class, C=Marks, D=Grade" in answer
    assert "Row 2: A=Aarav, B=8B, C=91, D=A" in answer


def test_read_sheet_names_the_sheets_that_exist(home):
    path = _workbook(home, rows=ROWS)
    with pytest.raises(SheetToolError) as error:
        _spec("read_sheet").handler(path=str(path), sheet="Numbers")
    assert "There is no sheet called 'Numbers'" in str(error.value)
    assert "Marks" in str(error.value)


def test_two_identical_rows_say_they_are_the_same():
    answer = _spec("diff_rows").handler(row_a="a\tb\tc", row_b="a\tb\tc")
    assert "are the same in all 3 cell(s)" in answer


def test_two_pasted_rows_name_the_cells_that_differ():
    answer = _spec("diff_rows").handler(
        row_a="Aarav\t8B\t91\tA", row_b="Aarav\t8C\t91\tB",
        label_a="Row 2", label_b="Row 4")
    assert "differ in 2 of 4 cell(s)" in answer
    assert "B: 8B vs 8C" in answer
    assert "D: A vs B" in answer
    assert "C: 91 vs 91" not in answer


def test_a_blank_cell_and_an_empty_string_are_the_same_thing():
    answer = _spec("diff_rows").handler(row_a="x\t\tz", row_b="x\t  \tz")
    assert "are the same in all 3 cell(s)" in answer


def test_a_number_is_compared_as_a_number():
    assert sheet_tools._same(10, 10.0)
    assert sheet_tools._same("10", " 10 ")
    assert not sheet_tools._same("10", "11")
    assert not sheet_tools._same(0, None)


def test_a_short_row_is_a_difference_at_the_end():
    answer = _spec("diff_rows").handler(row_a="a\tb", row_b="a\tb\tc")
    assert "differ in 1 of 3 cell(s)" in answer
    assert "C: empty vs c" in answer


def test_marking_writes_a_copy_and_leaves_the_original_alone(home):
    path = _workbook(home, rows=ROWS)
    before = path.read_bytes()
    answer = _spec("mark_sheet_diff").handler(
        path=str(path), row_a=3, row_b=4, sheet="Marks")
    assert path.read_bytes() == before, "the original workbook must not change"
    copy = home / "marks (differences).xlsx"
    assert copy.is_file()
    assert "marks (differences).xlsx" in answer
    assert "differ in 2 of 4 cell(s)" in answer
    assert "checked 4 yellow cell(s)" in answer

    from openpyxl import load_workbook

    sheet = load_workbook(copy)["Marks"]
    assert sheet.cell(row=3, column=2).fill.fgColor.rgb.upper().endswith("FFFF00")
    assert sheet.cell(row=4, column=2).fill.fgColor.rgb.upper().endswith("FFFF00")
    assert sheet.cell(row=3, column=3).fill.patternType is None
    assert sheet.cell(row=4, column=3).fill.patternType is None


def test_marking_the_same_values_writes_nothing(home):
    path = _workbook(home, rows=[["Name", "Class"], ["Aarav", "8B"], ["Aarav", "8B"]])
    answer = _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=3)
    assert "Nothing was written" in answer
    assert not (home / "marks (differences).xlsx").exists()


def test_marking_the_same_row_twice_asks_instead_of_guessing(home):
    path = _workbook(home, rows=ROWS)
    with pytest.raises(SheetToolError) as error:
        _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=2)
    assert "Which two rows did you mean?" in str(error.value)


def test_a_row_past_the_end_is_refused(home):
    path = _workbook(home, rows=ROWS)
    with pytest.raises(SheetToolError) as error:
        _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=99)
    assert "row 99 does not exist" in str(error.value)


def test_a_second_run_does_not_overwrite_the_first_copy(home):
    path = _workbook(home, rows=ROWS)
    _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=3)
    second = _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=4)
    assert "marks (differences " in second
    assert (home / "marks (differences).xlsx").is_file()


def test_a_csv_is_refused_with_a_way_forward(home):
    path = home / "marks.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(SheetToolError) as error:
        _spec("mark_sheet_diff").handler(path=str(path), row_a=1, row_b=2)
    assert "not an Excel workbook" in str(error.value)
    assert "paste the two rows" in str(error.value)


def test_a_workbook_outside_home_is_refused():
    with pytest.raises(FileToolError):
        _spec("read_sheet").validate({"path": "/etc/passwd"})


def test_marking_without_row_numbers_is_refused_rather_than_guessed():
    with pytest.raises(SheetToolError) as error:
        _spec("mark_sheet_diff").validate({"path": "~/marks.xlsx"})
    assert "will not guess which rows" in str(error.value)


def test_validation_normalises_the_arguments(home):
    checked = _spec("read_sheet").validate({"path": str(home / "marks.xlsx"), "rows": 900})
    assert checked == {"path": str(home / "marks.xlsx"), "sheet": "", "rows": 60}
    diff = _spec("diff_rows").validate({"row_a": "a\tb", "row_b": "a\tc"})
    assert diff["label_a"] == "Row 1" and diff["label_b"] == "Row 2"


def test_a_formula_is_compared_by_its_saved_value(home):
    from openpyxl import load_workbook

    path = _workbook(home, rows=[["a", "b"], [1, 2], [1, 2]])
    book = load_workbook(path)
    book["Marks"]["C1"] = "sum"
    book["Marks"]["C2"] = "=A2+B2"
    book["Marks"]["C3"] = "=A3+B3+1"
    book.save(path)
    # No Excel has ever calculated these, so the formulas themselves are compared.
    answer = _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=3)
    assert "differ in 1 of 3 cell(s)" in answer
    assert "C: =A2+B2 vs =A3+B3" in answer


def test_dates_are_compared_as_dates(home):
    path = _workbook(home, rows=[
        ["when"], [datetime.datetime(2027, 1, 2)], [datetime.datetime(2027, 1, 3)]])
    answer = _spec("mark_sheet_diff").handler(path=str(path), row_a=2, row_b=3)
    assert "2027-01-02 vs 2027-01-03" in answer
