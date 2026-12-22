"""Extract plain text (and per-page text for PDFs) from PDF and TXT files."""

from io import BytesIO
from typing import BinaryIO, Dict, List, Union

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from utils.text_cleaner import clean_text


class TextExtractionError(Exception):
    """Raised when text cannot be extracted from a document."""


def _to_bytes_io(file_data: Union[bytes, BinaryIO]) -> BytesIO:
    """Convert raw bytes or a file-like stream into a positioned BytesIO buffer."""
    if isinstance(file_data, (bytes, bytearray)):
        return BytesIO(file_data)
    file_data.seek(0)
    return BytesIO(file_data.read())


def extract_pdf_pages(file_data: Union[bytes, BinaryIO]) -> List[Dict[str, object]]:
    """Extract embedded text per page from a PDF using pypdf."""
    stream = _to_bytes_io(file_data)
    try:
        reader = PdfReader(stream)
    except PdfReadError as exc:
        raise TextExtractionError(f"Corrupted or unreadable PDF file: {exc}") from exc
    except Exception as exc:
        raise TextExtractionError(f"Failed to read PDF file: {exc}") from exc

    if reader.is_encrypted:
        raise TextExtractionError(
            "Encrypted or password-protected PDFs are not supported."
        )

    pages: List[Dict[str, object]] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            page_content = page.extract_text() or ""
        except Exception as exc:
            raise TextExtractionError(
                f"Error extracting text from PDF page {idx}: {exc}"
            ) from exc
        cleaned_page = clean_text(page_content)
        if cleaned_page:
            pages.append({"page": idx, "text": cleaned_page})

    if not pages:
        raise TextExtractionError(
            "No extractable text found in PDF. Image-only scanned PDFs are not supported."
        )
    return pages


def extract_pdf_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Extract combined embedded text from all non-empty PDF pages."""
    pages = extract_pdf_pages(file_data)
    return "\n".join(str(p["text"]) for p in pages).strip()


def extract_txt_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Decode UTF-8 text from a TXT file."""
    stream = _to_bytes_io(file_data)
    raw_bytes = stream.read()
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TextExtractionError(
            "TXT file must be valid UTF-8 encoded text."
        ) from exc

    if not clean_text(decoded):
        raise TextExtractionError("TXT file contains no readable text.")
    return decoded


def extract_text_and_pages(
    file_data: Union[bytes, BinaryIO], file_type: str
) -> Dict[str, object]:
    """Return both combined text and per-page entries for PDF/TXT files."""
    kind = (file_type or "").lower().lstrip(".")
    if kind == "pdf":
        pages = extract_pdf_pages(file_data)
        combined = "\n".join(str(p["text"]) for p in pages).strip()
        return {"text": combined, "pages": pages}
    if kind == "txt":
        text = extract_txt_text(file_data)
        cleaned = clean_text(text)
        return {"text": text, "pages": [{"page": 1, "text": cleaned}]}
    raise TextExtractionError(f"Unsupported file type for extraction: '{file_type}'.")


def extract_text(file_data: Union[bytes, BinaryIO], file_type: str) -> str:
    """Dispatch text extraction based on normalized file extension."""
    return str(extract_text_and_pages(file_data, file_type)["text"])
