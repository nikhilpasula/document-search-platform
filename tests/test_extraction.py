"""Tests for PDF and TXT text extraction and cleaning."""

from io import BytesIO
from pathlib import Path

from docx import Document as DocxDocument
from pptx import Presentation
import pytest
from pypdf import PdfWriter

from services.text_extractor import (
    TextExtractionError,
    extract_document,
    extract_docx_text,
    extract_pdf_text,
    extract_pptx_slides,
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


def test_extract_docx_and_md_and_csv():
    doc = DocxDocument()
    doc.add_paragraph("Computer Networks Lecture Notes")
    buf = BytesIO()
    doc.save(buf)
    assert "Computer Networks" in extract_docx_text(buf.getvalue())

    md_res = extract_document(b"# OS Deadlocks\nBanker algorithm", "md")
    assert "Banker algorithm" in md_res["pages"][0]["text"]

    csv_res = extract_document(b"code,name\nCN,Computer Networks", "csv")
    assert "Computer Networks" in csv_res["pages"][0]["text"]


def test_extract_pptx_slides():
    prs = Presentation()
    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "TCP Slow Start"
    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "Congestion Avoidance"
    buf = BytesIO()
    prs.save(buf)

    res = extract_pptx_slides(buf.getvalue())
    assert res["page_count"] == 2
    assert res["pages"][0]["page_no"] == 1
    assert "TCP Slow Start" in res["pages"][0]["text"]
    assert res["pages"][1]["page_no"] == 2
    assert "Congestion Avoidance" in res["pages"][1]["text"]
