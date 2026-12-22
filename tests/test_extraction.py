"""Tests for PDF and TXT text extraction and cleaning."""

from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter

from services.text_extractor import (
    TextExtractionError,
    extract_pdf_text,
    extract_text,
    extract_txt_text,
)
from utils.text_cleaner import clean_text, normalize_text

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_documents"


def test_extract_sample_txt():
    content = (SAMPLES_DIR / "os_deadlocks_notes.txt").read_bytes()
    text = extract_txt_text(content)
    assert "deadlock" in text.lower()
    assert "Banker" in text


def test_extract_sample_pdfs():
    for pdf_name in ("cn_unit4_tcp_congestion.pdf", "cn_question_paper_2025.pdf"):
        content = (SAMPLES_DIR / pdf_name).read_bytes()
        text = extract_text(content, "pdf")
        assert len(clean_text(text)) > 20


def test_reject_corrupted_pdf():
    with pytest.raises(TextExtractionError):
        extract_pdf_text(b"%PDF-1.4\ncorrupted-garbage-bytes")


def test_reject_encrypted_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret123")
    buf = BytesIO()
    writer.write(buf)

    with pytest.raises(TextExtractionError, match="Encrypted"):
        extract_pdf_text(buf.getvalue())


def test_reject_invalid_utf8_txt():
    with pytest.raises(TextExtractionError, match="UTF-8"):
        extract_txt_text(b"\xff\xfe\x00\x00invalid")


def test_extract_utf8_bom_txt():
    bom_bytes = b"\xef\xbb\xbfHospital SOP Header"
    assert extract_txt_text(bom_bytes) == "Hospital SOP Header"


def test_clean_and_normalize_text():
    raw = "  Amazon   Web\n\nServices   provides\tCloud Computing.  "
    assert clean_text(raw) == "Amazon Web Services provides Cloud Computing."
    assert normalize_text(raw) == "amazon web services provides cloud computing."
