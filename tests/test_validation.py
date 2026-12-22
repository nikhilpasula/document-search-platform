"""Tests for file, size, and filename validation."""

import pytest

from config import Config
from utils.validators import (
    ValidationError,
    sanitize_filename,
    validate_dynamodb_item_size,
    validate_extracted_text_size,
    validate_upload_file,
)


def test_sanitize_filename_removes_path_traversal():
    assert sanitize_filename("../../etc/passwd.txt") == "passwd.txt"
    assert sanitize_filename("my report (final).pdf") == "my_report_final_.pdf"


def test_valid_txt_passes():
    name, ext, size = validate_upload_file("notes.txt", b"Hello AWS")
    assert name == "notes.txt"
    assert ext == "txt"
    assert size == 9


def test_valid_pdf_passes():
    name, ext, size = validate_upload_file("guide.pdf", b"%PDF-1.4\n...")
    assert name == "guide.pdf"
    assert ext == "pdf"
    assert size == 12


def test_reject_empty_file():
    with pytest.raises(ValidationError) as exc:
        validate_upload_file("empty.txt", b"")
    assert exc.value.status_code == 400


def test_reject_unsupported_extension():
    with pytest.raises(ValidationError) as exc:
        validate_upload_file("malware.exe", b"MZ...")
    assert exc.value.status_code == 415


def test_reject_invalid_pdf_signature():
    with pytest.raises(ValidationError) as exc:
        validate_upload_file("fake.pdf", b"not actually a pdf")
    assert exc.value.status_code == 415


def test_reject_oversized_file():
    oversized = b"a" * (Config.MAX_FILE_SIZE_BYTES + 1)
    with pytest.raises(ValidationError) as exc:
        validate_upload_file("big.txt", oversized)
    assert exc.value.status_code == 413


def test_reject_oversized_extracted_text():
    too_long = "x" * (Config.MAX_EXTRACTED_TEXT_BYTES + 1)
    with pytest.raises(ValidationError) as exc:
        validate_extracted_text_size(too_long, too_long.lower())
    assert exc.value.status_code == 422


def test_reject_oversized_dynamodb_item():
    big_item = {"extracted_text": "x" * Config.MAX_DYNAMODB_ITEM_BYTES}
    with pytest.raises(ValidationError) as exc:
        validate_dynamodb_item_size(big_item)
    assert exc.value.status_code == 422
