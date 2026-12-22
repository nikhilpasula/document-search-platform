"""Tests for file, size, and CampusSearch academic taxonomy validation."""

import pytest

from config import Config
from utils.validators import (
    ValidationError,
    sanitize_filename,
    validate_academic_metadata,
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


def test_valid_docx_pptx_md_csv_and_bad_docx():
    assert validate_upload_file("notes.docx", b"PK\x03\x04...")[1] == "docx"
    assert validate_upload_file("slides.pptx", b"PK\x03\x04...")[1] == "pptx"
    assert validate_upload_file("readme.md", b"# Heading")[1] == "md"
    assert validate_upload_file("schedule.csv", b"a,b\n1,2")[1] == "csv"
    with pytest.raises(ValidationError) as exc:
        validate_upload_file("fake.docx", b"not a zip")
    assert exc.value.status_code == 415


def test_reject_oversized_file():
    oversized = b"a" * (Config.MAX_FILE_SIZE_BYTES + 1)
    with pytest.raises(ValidationError) as exc:
        validate_upload_file("big.txt", oversized)
    assert exc.value.status_code == 413


def test_reject_oversized_extracted_text():
    pages = [{"page_no": 1, "text": "x" * (Config.MAX_EXTRACTED_TEXT_BYTES + 1)}]
    with pytest.raises(ValidationError) as exc:
        validate_extracted_text_size(pages)
    assert exc.value.status_code == 422


def test_reject_oversized_dynamodb_item():
    big_item = {"pages": [{"page_no": 1, "text": "x" * Config.MAX_DYNAMODB_ITEM_BYTES}]}
    with pytest.raises(ValidationError) as exc:
        validate_dynamodb_item_size(big_item)
    assert exc.value.status_code == 422


def test_academic_metadata_validation():
    meta = validate_academic_metadata(
        {
            "title": "CN Unit IV Notes",
            "branch": "cse",
            "semester": "5",
            "subject_code": "cn",
            "document_category": "lecture_notes",
            "academic_year": "2025-2026",
            "unit": "4",
            "tags": "TCP, congestion control",
        }
    )
    assert meta["branch"] == "CSE"
    assert meta["subject_name"] == "Computer Networks"
    assert meta["semester"] == 5
    assert meta["unit"] == 4
    assert meta["tags"] == ["TCP", "congestion control"]

    # General circular allows semester 0
    circ = validate_academic_metadata(
        {
            "title": "Exam Schedule",
            "branch": "GENERAL",
            "subject_code": "GENERAL",
            "document_category": "CIRCULAR",
            "semester": "0",
            "academic_year": "2025-2026",
        }
    )
    assert circ["semester"] == 0

    with pytest.raises(ValidationError):
        validate_academic_metadata({"title": "Bad Year", "academic_year": "2025-2027"})
