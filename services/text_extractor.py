"""Extract plain text from PDF and TXT files."""

from io import BytesIO
from typing import BinaryIO, Union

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


def extract_pdf_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Extract embedded text from a PDF using pypdf."""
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

    pages_text = []
    for page in reader.pages:
        try:
            page_content = page.extract_text() or ""
        except Exception as exc:
            raise TextExtractionError(f"Error extracting text from PDF page: {exc}") from exc
        cleaned_page = page_content.strip()
        if cleaned_page:
            pages_text.append(cleaned_page)

    combined = "\n".join(pages_text).strip()
    if not clean_text(combined):
        raise TextExtractionError(
            "No extractable text found in PDF. Image-only scanned PDFs are not supported."
        )
    return combined


def extract_txt_text(file_data: Union[bytes, BinaryIO]) -> str:
    """Decode UTF-8 text from a TXT file."""
    stream = _to_bytes_io(file_data)
    raw_bytes = stream.read()
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TextExtractionError(
            "TXT file must be valid UTF-8 encoded text."
        ) from exc

    if not clean_text(decoded):
        raise TextExtractionError("TXT file contains no readable text.")
    return decoded


def extract_text(file_data: Union[bytes, BinaryIO], file_type: str) -> str:
    """Dispatch text extraction based on normalized file extension."""
    kind = (file_type or "").lower().lstrip(".")
    if kind == "pdf":
        return extract_pdf_text(file_data)
    if kind == "txt":
        return extract_txt_text(file_data)
    raise TextExtractionError(f"Unsupported file type for extraction: '{file_type}'.")
