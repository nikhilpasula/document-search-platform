"""Bounded text and page extraction for PDF, DOCX, PPTX, TXT, MD, and CSV."""

from io import BytesIO
from typing import BinaryIO, Dict, List, Union

from docx import Document as DocxDocument
from pptx import Presentation
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from config import Config
from utils.text_cleaner import clean_text


class TextExtractionError(Exception):
    """Raised when text cannot be extracted from a document."""


def _to_bytes_io(file_data: Union[bytes, BinaryIO]) -> BytesIO:
    if isinstance(file_data, (bytes, bytearray)):
        return BytesIO(file_data)
    file_data.seek(0)
    return BytesIO(file_data.read())


def extract_pdf_pages(file_data: Union[bytes, BinaryIO]) -> Dict[str, object]:
    """Extract embedded text per 1-based physical page from a PDF."""
    stream = _to_bytes_io(file_data)
    try:
        reader = PdfReader(stream)
    except PdfReadError as exc:
        raise TextExtractionError(f"Corrupted or unreadable PDF file: {exc}") from exc
    except Exception as exc:
        raise TextExtractionError(f"Failed to read PDF file: {exc}") from exc

    if reader.is_encrypted:
        raise TextExtractionError("Encrypted or password-protected PDFs are not supported.")

    total_pages = len(reader.pages)
    if total_pages > Config.MAX_PDF_PAGES:
        raise TextExtractionError(
            f"PDF exceeds the maximum page limit of {Config.MAX_PDF_PAGES} pages."
        )

    pages: List[Dict[str, object]] = []
    blank_pages = 0
    for idx, page in enumerate(reader.pages, start=1):
        try:
            page_content = page.extract_text() or ""
        except Exception as exc:
            raise TextExtractionError(
                f"Error extracting text from PDF page {idx}: {exc}"
            ) from exc
        cleaned_page = clean_text(page_content)
        if cleaned_page:
            pages.append({"page_no": idx, "text": cleaned_page})
        else:
            blank_pages += 1

    if not pages:
        raise TextExtractionError(
            "No extractable text found in PDF. Image-only scanned PDFs are not supported."
        )
    return {"page_count": total_pages, "pages": pages, "blank_pages": blank_pages}


def extract_pdf_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Extract combined embedded text from all non-empty PDF pages."""
    result = extract_pdf_pages(file_data)
    return "\n".join(str(p["text"]) for p in result["pages"]).strip()


def extract_txt_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Decode UTF-8 (including BOM) text from TXT, MD, or CSV files."""
    stream = _to_bytes_io(file_data)
    raw_bytes = stream.read()
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TextExtractionError("Text file must be valid UTF-8 encoded text.") from exc

    if not clean_text(decoded):
        raise TextExtractionError("Text file contains no readable text.")
    return decoded


def extract_docx_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Extract paragraphs and table text from a Word (.docx) file."""
    stream = _to_bytes_io(file_data)
    try:
        doc = DocxDocument(stream)
    except Exception as exc:
        raise TextExtractionError(f"Corrupted or unreadable DOCX file: {exc}") from exc

    chunks: List[str] = []
    for para in doc.paragraphs:
        if para.text and para.text.strip():
            chunks.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            row_vals = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
            if row_vals:
                chunks.append(" ".join(row_vals))

    combined = clean_text(" ".join(chunks))
    if not combined:
        raise TextExtractionError("DOCX file contains no readable text.")
    return combined


def extract_pptx_slides(file_data: Union[bytes, BinaryIO]) -> Dict[str, object]:
    """Extract text per 1-based slide from a PowerPoint (.pptx) presentation."""
    stream = _to_bytes_io(file_data)
    try:
        prs = Presentation(stream)
    except Exception as exc:
        raise TextExtractionError(f"Corrupted or unreadable PPTX file: {exc}") from exc

    total_slides = len(prs.slides)
    if total_slides > Config.MAX_PDF_PAGES:
        raise TextExtractionError(
            f"PPTX exceeds the maximum slide limit of {Config.MAX_PDF_PAGES} slides."
        )

    pages: List[Dict[str, object]] = []
    blank_slides = 0
    for idx, slide in enumerate(prs.slides, start=1):
        chunks: List[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    chunks.append(txt)
            if getattr(shape, "has_table", False) and shape.table:
                for row in shape.table.rows:
                    row_vals = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
                    if row_vals:
                        chunks.append(" ".join(row_vals))
        cleaned_slide = clean_text(" ".join(chunks))
        if cleaned_slide:
            pages.append({"page_no": idx, "text": cleaned_slide})
        else:
            blank_slides += 1

    if not pages:
        raise TextExtractionError("PPTX presentation contains no readable text.")
    return {"page_count": total_slides, "pages": pages, "blank_pages": blank_slides}


def extract_document(file_data: Union[bytes, BinaryIO], file_type: str) -> Dict[str, object]:
    """Return CampusSearch page/slide-preserving extraction contract."""
    kind = (file_type or "").lower().lstrip(".")
    if kind == "pdf":
        return extract_pdf_pages(file_data)
    if kind == "pptx":
        return extract_pptx_slides(file_data)
    if kind == "docx":
        return {"page_count": 0, "pages": [{"text": extract_docx_text(file_data)}], "blank_pages": 0}
    if kind in {"txt", "md", "csv"}:
        raw = extract_txt_text(file_data)
        return {"page_count": 0, "pages": [{"text": clean_text(raw)}], "blank_pages": 0}
    raise TextExtractionError(f"Unsupported file type for extraction: '{file_type}'.")


def extract_text(file_data: Union[bytes, BinaryIO], file_type: str) -> str:
    """Dispatch combined text extraction."""
    res = extract_document(file_data, file_type)
    return "\n".join(str(p["text"]) for p in res["pages"]).strip()
