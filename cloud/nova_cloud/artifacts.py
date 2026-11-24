"""In-memory, schema-validated office artifact generation.

These builders return bytes only. They do not write to disk, run macros, fetch
remote templates, or execute formulas. A future isolated job worker will own
artifact persistence and delivery.
"""
from io import BytesIO
import re
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from pptx import Presentation
from pptx.util import Inches, Pt

MAX_ARTIFACT_BYTES = 25_000_000
MAX_SLIDES = 60
MAX_SHEETS = 10
MAX_ROWS = 1000
MAX_COLUMNS = 30


class ArtifactValidationError(ValueError):
    """Raised when a document-generation specification is invalid."""


def _text(value: Any, field: str, limit: int) -> str:
    if (
        not isinstance(value, str) or not value.strip() or len(value) > limit
        or any(ord(char) < 32 for char in value)
    ):
        raise ArtifactValidationError(f"{field} must be plain text of at most {limit} characters.")
    return value.strip()


def _exact_keys(value: Any, required: set[str], optional: set[str], field: str) -> dict:
    if not isinstance(value, dict) or not required.issubset(value) or not set(value).issubset(required | optional):
        raise ArtifactValidationError(f"{field} has missing or unsupported fields.")
    return value


def _finish(buffer: BytesIO, filename: str, media_type: str) -> dict:
    data = buffer.getvalue()
    if not data or len(data) > MAX_ARTIFACT_BYTES:
        raise ArtifactValidationError("Generated artifact is empty or exceeds the size limit.")
    return {
        "filename": filename,
        "media_type": media_type,
        "content": data,
        "size_bytes": len(data),
    }


def build_presentation(spec: dict) -> dict:
    """Build a simple editable PPTX from a bounded slide outline."""
    spec = _exact_keys(spec, {"title", "slides"}, set(), "Presentation")
    title = _text(spec["title"], "Presentation title", 180)
    slides = spec["slides"]
    if not isinstance(slides, list) or not 1 <= len(slides) <= MAX_SLIDES:
        raise ArtifactValidationError(f"Presentation must contain 1 to {MAX_SLIDES} slides.")

    presentation = Presentation()
    presentation.core_properties.title = title
    cover = presentation.slides.add_slide(presentation.slide_layouts[0])
    cover.shapes.title.text = title
    if cover.placeholders and len(cover.placeholders) > 1:
        cover.placeholders[1].text = "Created with NOVA"

    for index, raw_slide in enumerate(slides, start=1):
        slide_spec = _exact_keys(raw_slide, {"heading", "bullets"}, set(), f"Slide {index}")
        heading = _text(slide_spec["heading"], f"Slide {index} heading", 140)
        bullets = slide_spec["bullets"]
        if not isinstance(bullets, list) or not 1 <= len(bullets) <= 10:
            raise ArtifactValidationError(f"Slide {index} must contain 1 to 10 bullet points.")
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = heading
        body = slide.placeholders[1].text_frame
        body.clear()
        for bullet_index, raw_bullet in enumerate(bullets):
            bullet = _text(raw_bullet, f"Slide {index} bullet", 400)
            paragraph = body.paragraphs[0] if bullet_index == 0 else body.add_paragraph()
            paragraph.text = bullet
            paragraph.level = 0
            paragraph.font.size = Pt(22)

    buffer = BytesIO()
    presentation.save(buffer)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-")[:60] or "NOVA-Presentation"
    return _finish(buffer, f"{safe_name}.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation")


def build_document(spec: dict) -> dict:
    """Build an editable DOCX with headings, paragraphs and bullet lists."""
    spec = _exact_keys(spec, {"title", "sections"}, set(), "Document")
    title = _text(spec["title"], "Document title", 180)
    sections = spec["sections"]
    if not isinstance(sections, list) or not 1 <= len(sections) <= 100:
        raise ArtifactValidationError("Document must contain 1 to 100 sections.")

    document = Document()
    document.core_properties.title = title
    document.add_heading(title, level=0)
    for index, raw_section in enumerate(sections, start=1):
        section = _exact_keys(raw_section, {"heading"}, {"paragraphs", "bullets"}, f"Section {index}")
        heading = _text(section["heading"], f"Section {index} heading", 140)
        paragraphs = section.get("paragraphs", [])
        bullets = section.get("bullets", [])
        if not isinstance(paragraphs, list) or len(paragraphs) > 20:
            raise ArtifactValidationError(f"Section {index} has too many paragraphs.")
        if not isinstance(bullets, list) or len(bullets) > 20:
            raise ArtifactValidationError(f"Section {index} has too many bullets.")
        if not paragraphs and not bullets:
            raise ArtifactValidationError(f"Section {index} needs paragraph or bullet content.")
        document.add_heading(heading, level=1)
        for paragraph in paragraphs:
            document.add_paragraph(_text(paragraph, f"Section {index} paragraph", 4000))
        for bullet in bullets:
            document.add_paragraph(_text(bullet, f"Section {index} bullet", 800), style="List Bullet")

    buffer = BytesIO()
    document.save(buffer)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-")[:60] or "NOVA-Document"
    return _finish(buffer, f"{safe_name}.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


def _safe_cell(value: Any, field: str):
    if value is None or type(value) in (int, float, bool):
        return value
    if not isinstance(value, str) or len(value) > 2000 or any(ord(char) < 32 for char in value):
        raise ArtifactValidationError(f"{field} must be a short text, number, boolean or empty cell.")
    # Treat untrusted strings as text, never as spreadsheet formulas.
    if value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def build_spreadsheet(spec: dict) -> dict:
    """Build a macro-free XLSX; untrusted strings are stored as literal text."""
    spec = _exact_keys(spec, {"title", "sheets"}, set(), "Spreadsheet")
    title = _text(spec["title"], "Spreadsheet title", 180)
    sheets = spec["sheets"]
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= MAX_SHEETS:
        raise ArtifactValidationError(f"Spreadsheet must contain 1 to {MAX_SHEETS} sheets.")

    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.title = title
    seen_names = set()
    for sheet_index, raw_sheet in enumerate(sheets, start=1):
        sheet_spec = _exact_keys(raw_sheet, {"name", "columns", "rows"}, set(), f"Sheet {sheet_index}")
        name = _text(sheet_spec["name"], f"Sheet {sheet_index} name", 31)
        if any(char in name for char in "[]:*?/\\") or name.startswith("'") or name.endswith("'"):
            raise ArtifactValidationError(f"Sheet {sheet_index} has an invalid Excel sheet name.")
        if name.casefold() in seen_names:
            raise ArtifactValidationError("Spreadsheet sheet names must be unique.")
        seen_names.add(name.casefold())
        columns = sheet_spec["columns"]
        rows = sheet_spec["rows"]
        if not isinstance(columns, list) or not 1 <= len(columns) <= MAX_COLUMNS:
            raise ArtifactValidationError(f"Sheet {sheet_index} needs 1 to {MAX_COLUMNS} columns.")
        if not isinstance(rows, list) or len(rows) > MAX_ROWS:
            raise ArtifactValidationError(f"Sheet {sheet_index} exceeds the row limit.")
        clean_columns = [_text(column, f"Sheet {sheet_index} column", 100) for column in columns]
        worksheet = workbook.create_sheet(name)
        worksheet.append(clean_columns)
        for cell in worksheet[1]:
            cell.font = Font(bold=True)
        for row_index, row in enumerate(rows, start=1):
            if not isinstance(row, list) or len(row) != len(clean_columns):
                raise ArtifactValidationError(f"Sheet {sheet_index} row {row_index} does not match the column count.")
            worksheet.append([
                _safe_cell(value, f"Sheet {sheet_index} row {row_index}")
                for value in row
            ])
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions

    buffer = BytesIO()
    workbook.save(buffer)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-")[:60] or "NOVA-Spreadsheet"
    return _finish(buffer, f"{safe_name}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def build_pdf(spec: dict) -> dict:
    """Build a text-first PDF using Platypus; all user text is XML-escaped."""
    spec = _exact_keys(spec, {"title", "sections"}, set(), "PDF")
    title = _text(spec["title"], "PDF title", 180)
    sections = spec["sections"]
    if not isinstance(sections, list) or not 1 <= len(sections) <= 100:
        raise ArtifactValidationError("PDF must contain 1 to 100 sections.")

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "NovaTitle", parent=styles["Title"], alignment=TA_CENTER,
        fontName="Helvetica-Bold", fontSize=22, leading=27, spaceAfter=12,
    )
    heading_style = ParagraphStyle(
        "NovaHeading", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=14, leading=18, spaceBefore=10, spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "NovaBody", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=10, leading=15, spaceAfter=6,
    )
    story = [Paragraph(escape(title), title_style), HRFlowable(width="100%", color=colors.HexColor("#7A8798")), Spacer(1, 7 * mm)]
    for index, raw_section in enumerate(sections, start=1):
        section = _exact_keys(raw_section, {"heading"}, {"paragraphs", "bullets"}, f"Section {index}")
        heading = _text(section["heading"], f"Section {index} heading", 140)
        paragraphs = section.get("paragraphs", [])
        bullets = section.get("bullets", [])
        if not isinstance(paragraphs, list) or len(paragraphs) > 20:
            raise ArtifactValidationError(f"Section {index} has too many paragraphs.")
        if not isinstance(bullets, list) or len(bullets) > 20:
            raise ArtifactValidationError(f"Section {index} has too many bullets.")
        if not paragraphs and not bullets:
            raise ArtifactValidationError(f"Section {index} needs paragraph or bullet content.")
        story.append(Paragraph(escape(heading), heading_style))
        for paragraph in paragraphs:
            story.append(Paragraph(escape(_text(paragraph, f"Section {index} paragraph", 4000)), body_style))
        if bullets:
            items = [
                ListItem(Paragraph(escape(_text(bullet, f"Section {index} bullet", 800)), body_style))
                for bullet in bullets
            ]
            story.append(ListFlowable(items, bulletType="bullet", leftIndent=16, bulletFontName="Helvetica"))
            story.append(Spacer(1, 3 * mm))

    buffer = BytesIO()
    pdf = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=20 * mm, leftMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm, title=title, author="NOVA",
    )
    pdf.build(story)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-")[:60] or "NOVA-Document"
    return _finish(buffer, f"{safe_name}.pdf", "application/pdf")
