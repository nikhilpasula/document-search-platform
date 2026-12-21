"""Input, file, and size validation helpers."""

import json
import os
import re
from typing import Tuple

from config import Config


class ValidationError(Exception):
    """Raised when an uploaded file or query fails validation."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def sanitize_filename(filename: str) -> str:
    """Strip directory paths and unsafe characters from a filename."""
    base = os.path.basename((filename or "").strip())
    # Replace anything outside alphanumerics, dot, hyphen, underscore with underscore
    sanitized = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    sanitized = re.sub(r"_+", "_", sanitized).strip("._")
    return sanitized


def validate_upload_file(filename: str, file_bytes: bytes) -> Tuple[str, str, int]:
    """Validate filename, extension, and size.

    Returns:
        Tuple of (sanitized_filename, file_type, file_size_bytes).
    Raises:
        ValidationError: With appropriate HTTP status code (400, 413, 415).
    """
    if not filename or not filename.strip():
        raise ValidationError("No file selected. Please choose a PDF or TXT file.", 400)

    sanitized = sanitize_filename(filename)
    if not sanitized or "." not in sanitized:
        raise ValidationError("Invalid filename. File must have a .pdf or .txt extension.", 400)

    ext = sanitized.rsplit(".", 1)[1].lower()
    if ext not in Config.ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file type '.{ext}'. Only PDF and TXT files are allowed.", 415
        )

    file_size = len(file_bytes)
    if file_size == 0:
        raise ValidationError("Uploaded file is empty.", 400)

    if file_size > Config.MAX_FILE_SIZE_BYTES:
        max_mb = Config.MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise ValidationError(
            f"File exceeds the maximum allowed size of {max_mb} MB.", 413
        )

    if ext == "pdf" and not file_bytes.lstrip().startswith(b"%PDF-"):
        raise ValidationError("Invalid PDF file signature.", 415)

    return sanitized, ext, file_size


def validate_extracted_text_size(extracted_text: str, searchable_text: str) -> None:
    """Ensure extracted and searchable text stay within 128 KiB each."""
    limit = Config.MAX_EXTRACTED_TEXT_BYTES
    if len(extracted_text.encode("utf-8")) > limit:
        raise ValidationError(
            "Extracted text exceeds the 128 KiB limit and cannot be indexed.", 422
        )
    if len(searchable_text.encode("utf-8")) > limit:
        raise ValidationError(
            "Searchable text exceeds the 128 KiB limit and cannot be indexed.", 422
        )


def validate_dynamodb_item_size(item: dict) -> None:
    """Ensure serialized DynamoDB item stays below the 400 KB limit."""
    approx_bytes = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
    if approx_bytes >= Config.MAX_DYNAMODB_ITEM_BYTES:
        raise ValidationError(
            "Document record exceeds DynamoDB's 400 KB item size limit.", 422
        )
