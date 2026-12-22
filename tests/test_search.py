"""Tests for keyword search and Flask API endpoints (with mocked AWS)."""

from io import BytesIO
from pathlib import Path

import pytest

import app as app_module
from services.s3_service import S3ServiceError
from services.search_service import generate_snippet, match_keywords, search_documents
from utils.validators import ValidationError

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_documents"


def test_match_keywords_case_insensitive_and():
    text = "AWS provides cloud security services."
    assert match_keywords(text, ["cloud", "security"]) is True
    assert match_keywords(text, ["CLOUD", "AWS"]) is True
    assert match_keywords(text, ["cloud", "blockchain"]) is False


def test_generate_snippet_centers_around_match():
    long_text = ("A" * 120) + " Amazon S3 stores private documents securely " + ("B" * 120)
    snippet = generate_snippet(long_text, ["private"], window=80)
    assert "private" in snippet
    assert snippet.startswith("...")
    assert snippet.endswith("...")


def test_search_documents_empty_query_rejected():
    with pytest.raises(ValidationError) as exc:
        search_documents("   ")
    assert exc.value.status_code == 400


@pytest.fixture
def client(monkeypatch):
    """Flask test client backed by in-memory S3 and DynamoDB fakes."""
    fake_db = {}
    fake_s3 = {}

    def fake_create_document(metadata):
        fake_db[metadata["document_id"]] = dict(metadata)
        return metadata

    def fake_update_document(doc_id, data):
        fake_db[doc_id].update(data)
        return fake_db[doc_id]

    def fake_get_document(doc_id):
        return fake_db.get(doc_id)

    def fake_list_documents(status_filter=None):
        items = list(fake_db.values())
        if status_filter:
            items = [i for i in items if i.get("status") == status_filter]
        return sorted(items, key=lambda i: i.get("uploaded_at", ""), reverse=True)

    def fake_upload_document(file_bytes, s3_key, content_type="application/octet-stream"):
        fake_s3[s3_key] = file_bytes
        return s3_key

    def fake_delete_document(s3_key):
        fake_s3.pop(s3_key, None)

    def fake_generate_download_url(s3_key, filename="", expires_in=300):
        return f"https://example-s3.local/{s3_key}?expires={expires_in}"

    monkeypatch.setattr(app_module, "create_document", fake_create_document)
    monkeypatch.setattr(app_module, "update_document", fake_update_document)
    monkeypatch.setattr(app_module, "get_document", fake_get_document)
    monkeypatch.setattr(app_module, "list_documents", fake_list_documents)
    monkeypatch.setattr("services.search_service.list_documents", fake_list_documents)
    monkeypatch.setattr(app_module, "upload_document", fake_upload_document)
    monkeypatch.setattr(app_module, "delete_document", fake_delete_document)
    monkeypatch.setattr(app_module, "generate_download_url", fake_generate_download_url)
    monkeypatch.setattr(app_module, "delete_document_record", lambda doc_id: fake_db.pop(doc_id, None))

    flask_app = app_module.create_app()
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as test_client:
        yield test_client, fake_db, fake_s3


def test_health_endpoint(client):
    test_client, _, _ = client
    res = test_client.get("/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}


def test_index_page_renders(client):
    test_client, _, _ = client
    res = test_client.get("/")
    assert res.status_code == 200
    assert b"DocSearch" in res.data


def test_upload_search_and_download_workflow(client):
    test_client, fake_db, fake_s3 = client

    # 1. Upload valid PDF and TXT
    pdf_bytes = (SAMPLES_DIR / "aws_notes.pdf").read_bytes()
    res_pdf = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(pdf_bytes), "aws_notes.pdf")},
        content_type="multipart/form-data",
    )
    assert res_pdf.status_code == 201
    pdf_json = res_pdf.get_json()
    assert pdf_json["success"] is True
    assert pdf_json["status"] == "COMPLETED"
    doc_id = pdf_json["document_id"]

    # Duplicate filename creates a distinct document_id
    res_dup = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(pdf_bytes), "aws_notes.pdf")},
        content_type="multipart/form-data",
    )
    assert res_dup.status_code == 201
    assert res_dup.get_json()["document_id"] != doc_id

    txt_bytes = (SAMPLES_DIR / "python_notes.txt").read_bytes()
    res_txt = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(txt_bytes), "python_notes.txt")},
        content_type="multipart/form-data",
    )
    assert res_txt.status_code == 201

    # 2. List documents
    list_res = test_client.get("/api/documents")
    assert list_res.status_code == 200
    assert list_res.get_json()["total"] == 3

    # 3. Search existing uppercase & multi-keyword
    search_res = test_client.get("/api/search?q=FLASK+BOTO3")
    assert search_res.status_code == 200
    s_json = search_res.get_json()
    assert s_json["total_results"] == 1
    assert s_json["documents"][0]["filename"] == "python_notes.txt"

    # 4. Search nonexistent keyword -> fallback message
    no_match = test_client.get("/api/search?q=blockchain")
    assert no_match.status_code == 200
    nm_json = no_match.get_json()
    assert nm_json["total_results"] == 0
    assert nm_json["message"] == "No matching documents found."

    # 5. Details & Download
    detail_res = test_client.get(f"/api/documents/{doc_id}")
    assert detail_res.status_code == 200
    assert "extracted_text" in detail_res.get_json()

    dl_res = test_client.get(f"/api/documents/{doc_id}/download?format=json")
    assert dl_res.status_code == 200
    assert "https://example-s3.local/uploads/" in dl_res.get_json()["download_url"]
    assert len(fake_s3) == 3
    assert len(fake_db) == 3

    # 6. Delete document
    del_res = test_client.delete(f"/api/documents/{doc_id}")
    assert del_res.status_code == 200
    assert del_res.get_json()["success"] is True
    assert doc_id not in fake_db
    assert len(fake_s3) == 2


def test_corrupt_pdf_marks_failed_and_cleans_s3(client):
    test_client, fake_db, fake_s3 = client
    res = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(b"%PDF-1.4\nbroken"), "broken.pdf")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 422
    body = res.get_json()
    assert body["success"] is False
    assert body["status"] == "FAILED"
    assert len(fake_s3) == 0
    assert fake_db[body["document_id"]]["status"] == "FAILED"


def test_aws_outage_handled_gracefully(client, monkeypatch):
    test_client, _, _ = client

    def fail_s3(*_args, **_kwargs):
        raise S3ServiceError("Connection timeout")

    monkeypatch.setattr(app_module, "upload_document", fail_s3)
    res = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(b"hello world"), "hello.txt")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 503
    assert "Connection timeout" not in res.get_json()["error"]
