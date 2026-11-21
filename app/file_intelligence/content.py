"""Optional, local-only text extraction for supported document formats.

Install requirements-content.txt to enable PDF, DOCX, PPTX and XLSX parsing.
No document content is sent to a network service by this module.
"""
from pathlib import Path

SUPPORTED_TEXT = {".txt", ".md", ".csv", ".log"}
SUPPORTED_DOCUMENTS = {".pdf", ".docx", ".pptx", ".xlsx"}


def extract_text(file_path, max_chars=200_000, max_file_bytes=50 * 1024 * 1024):
    path = Path(file_path)
    try:
        if path.stat().st_size > max_file_bytes:
            return ""
        suffix = path.suffix.lower()
        if suffix in SUPPORTED_TEXT:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                return stream.read(max_chars)
        if suffix == ".pdf":
            import fitz
            chunks = []
            total = 0
            with fitz.open(path) as document:
                for page in document:
                    remaining = max_chars - total
                    if remaining <= 0:
                        break
                    piece = page.get_text("text")[:remaining]
                    chunks.append(piece)
                    total += len(piece)
            return "\n".join(chunks)
        if suffix == ".docx":
            from docx import Document
            document = Document(path)
            chunks = [p.text for p in document.paragraphs]
            for table in document.tables:
                for row in table.rows:
                    chunks.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(chunks)[:max_chars]
        if suffix == ".pptx":
            from pptx import Presentation
            presentation = Presentation(path)
            chunks = []
            total = 0
            for slide in presentation.slides:
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        piece = shape.text[:max_chars - total]
                        chunks.append(piece)
                        total += len(piece)
                        if total >= max_chars:
                            return "\n".join(chunks)
            return "\n".join(chunks)
        if suffix == ".xlsx":
            from openpyxl import load_workbook
            workbook = load_workbook(path, read_only=True, data_only=True)
            chunks = []
            total = 0
            try:
                for sheet in workbook.worksheets:
                    for row in sheet.iter_rows(values_only=True):
                        line = " | ".join(str(value) for value in row if value is not None)
                        if line:
                            piece = line[:max_chars - total]
                            chunks.append(piece)
                            total += len(piece)
                        if total >= max_chars:
                            return "\n".join(chunks)
            finally:
                workbook.close()
            return "\n".join(chunks)
    except (OSError, ValueError, RuntimeError, ImportError, Exception):
        # A damaged file or missing optional parser must not stop a folder scan.
        return ""
    return ""
