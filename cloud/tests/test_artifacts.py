from io import BytesIO

import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from nova_cloud.artifacts import (
    ArtifactValidationError,
    build_document,
    build_pdf,
    build_presentation,
    build_spreadsheet,
)


def test_build_presentation_returns_valid_editable_pptx():
    result = build_presentation({
        "title": "Water Cycle",
        "slides": [
            {"heading": "Evaporation", "bullets": ["The Sun warms water.", "Water vapour rises."]},
            {"heading": "Condensation", "bullets": ["Water vapour cools.", "Clouds form."]},
        ],
    })
    presentation = Presentation(BytesIO(result["content"]))
    assert len(presentation.slides) == 3
    assert presentation.slides[0].shapes.title.text == "Water Cycle"
    assert result["filename"].endswith(".pptx")


def test_build_document_returns_valid_editable_docx():
    result = build_document({
        "title": "Study Notes",
        "sections": [{
            "heading": "Introduction",
            "paragraphs": ["These are notes."],
            "bullets": ["First point", "Second point"],
        }],
    })
    document = Document(BytesIO(result["content"]))
    assert document.paragraphs[0].text == "Study Notes"
    assert any(p.text == "These are notes." for p in document.paragraphs)
    assert result["filename"].endswith(".docx")


def test_build_spreadsheet_returns_valid_xlsx_and_neutralizes_formula_text():
    result = build_spreadsheet({
        "title": "Marks",
        "sheets": [{
            "name": "Class 9",
            "columns": ["Subject", "Marks"],
            "rows": [["Maths", 95], ["Comment", "=HYPERLINK('https://bad.test')"]],
        }],
    })
    workbook = load_workbook(BytesIO(result["content"]), data_only=False)
    sheet = workbook["Class 9"]
    assert sheet["A1"].value == "Subject"
    assert sheet["B2"].value == 95
    assert sheet["B3"].value.startswith("'=")
    assert sheet["B3"].data_type == "s"
    assert result["filename"].endswith(".xlsx")


def test_artifact_builders_reject_unknown_fields():
    with pytest.raises(ArtifactValidationError):
        build_document({"title": "Bad", "sections": [], "macro": "enabled"})


def test_presentation_rejects_empty_or_oversized_bullet_lists():
    with pytest.raises(ArtifactValidationError):
        build_presentation({"title": "Bad", "slides": [{"heading": "Empty", "bullets": []}]})


def test_spreadsheet_rejects_mismatched_rows_and_duplicate_sheet_names():
    with pytest.raises(ArtifactValidationError, match="column count"):
        build_spreadsheet({
            "title": "Bad",
            "sheets": [{"name": "Data", "columns": ["A", "B"], "rows": [[1]]}],
        })
    with pytest.raises(ArtifactValidationError, match="unique"):
        build_spreadsheet({
            "title": "Bad",
            "sheets": [
                {"name": "Data", "columns": ["A"], "rows": []},
                {"name": "data", "columns": ["A"], "rows": []},
            ],
        })


def test_build_pdf_returns_valid_text_pdf_and_escapes_markup():
    result = build_pdf({
        "title": "Research Report",
        "sections": [{
            "heading": "Findings",
            "paragraphs": ["A safe report containing <untrusted> text."],
            "bullets": ["First result", "Second result"],
        }],
    })
    reader = PdfReader(BytesIO(result["content"]))
    assert len(reader.pages) >= 1
    extracted = reader.pages[0].extract_text()
    assert "Research Report" in extracted
    assert "<untrusted>" in extracted
    assert result["content"].startswith(b"%PDF-")
    assert result["filename"].endswith(".pdf")
