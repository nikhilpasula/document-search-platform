"""Bounded text and page extraction for PDF and TXT academic documents."""

from io import BytesIO
from typing import BinaryIO, Dict, List, Union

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
    """Decode UTF-8 (including BOM) text from a TXT file."""
    stream = _to_bytes_io(file_data)
    raw_bytes = stream.read()
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TextExtractionError("TXT file must be valid UTF-8 encoded text.") from exc

    if not clean_text(decoded):
        raise TextExtractionError("TXT file contains no readable text.")
    return decoded


def extract_document(file_data: Union[bytes, BinaryIO], file_type: str) -> Dict[str, object]:
    """Return CampusSearch page-preserving extraction contract."""
    kind = (file_type or "").lower().lstrip(".")
    if kind == "pdf":
        return extract_pdf_pages(file_data)
    if kind == "txt":
        raw = extract_txt_text(file_data)
        cleaned = clean_text(raw)
        return {"page_count": 0, "pages": [{"text": cleaned}], "blank_pages": 0}
    raise TextExtractionError(f"Unsupported file type for extraction: '{file_type}'.")


def extract_text(file_data: Union[bytes, BinaryIO], file_type: str) -> str:
    """Dispatch combined text extraction."""
    res = extract_document(file_data, file_type)
    return "\n".join(str(p["text"]) for p in res["pages"]).strip()
