"""Tests for keyword search, page citations, role authorization, and Flask APIs."""

from io import BytesIO
from pathlib import Path

import pytest

import app as app_module
from services.s3_service import S3ServiceError
from services.search_service import find_matched_pages, generate_snippet, match_keywords, search_documents
from utils.validators import ValidationError

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_documents"


def test_match_keywords_case_insensitive_and():
    text = "AWS provides cloud security services."
    assert match_keywords(text, ["cloud", "security"]) is True
    assert match_keywords(text, ["CLOUD", "AWS"]) is True
    assert match_keywords(text, ["cloud", "blockchain"]) is False


def test_find_matched_pages_returns_exact_page():
    pages = [
        {"page": 1, "text": "Patient DEMO-P001 admission overview and vitals."},
        {"page": 2, "text": "Discharge medication schedule and follow-up instructions."},
    ]
    matched, best = find_matched_pages(pages, ["discharge", "follow-up"])
    assert matched == [2]
    assert "Discharge medication" in best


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
    """Flask test client backed by in-memory S3, DynamoDB, and audit fakes."""
    fake_db = {}
    fake_s3 = {}
    fake_audit = []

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

    def fake_log_audit(event_type, actor_role, target_id="", target_name="", details=""):
        fake_audit.append(
            {
                "event_type": event_type,
                "actor_role": actor_role,
                "target_id": target_id,
                "target_name": target_name,
                "details": details,
                "timestamp": "2026-12-22T10:00:00Z",
            }
        )

    monkeypatch.setattr(app_module, "create_document", fake_create_document)
    monkeypatch.setattr(app_module, "update_document", fake_update_document)
    monkeypatch.setattr(app_module, "get_document", fake_get_document)
    monkeypatch.setattr(app_module, "list_documents", fake_list_documents)
    monkeypatch.setattr("services.search_service.list_documents", fake_list_documents)
    monkeypatch.setattr(app_module, "upload_document", fake_upload_document)
    monkeypatch.setattr(app_module, "delete_document", fake_delete_document)
    monkeypatch.setattr(app_module, "generate_download_url", fake_generate_download_url)
    monkeypatch.setattr(app_module, "delete_document_record", lambda doc_id: fake_db.pop(doc_id, None))
    monkeypatch.setattr(app_module, "log_audit_event", fake_log_audit)
    monkeypatch.setattr(app_module, "list_audit_logs", lambda limit=60: list(reversed(fake_audit))[:limit])

    flask_app = app_module.create_app()
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as test_client:
        yield test_client, fake_db, fake_s3, fake_audit


def test_health_endpoint(client):
    test_client, _, _, _ = client
    res = test_client.get("/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}


def test_index_page_renders(client):
    test_client, _, _, _ = client
    res = test_client.get("/")
    assert res.status_code == 200
    assert b"DocSearch" in res.data


def test_healthcare_upload_page_citation_and_role_authorization(client):
    test_client, fake_db, fake_s3, fake_audit = client

    # 1. Upload multi-page synthetic discharge summary (restricted to clinical_restricted)
    pdf_bytes = (SAMPLES_DIR / "demo_p001_discharge_summary.pdf").read_bytes()
    res_pdf = test_client.post(
        "/api/upload",
        data={
            "file": (BytesIO(pdf_bytes), "demo_p001_discharge_summary.pdf"),
            "domain": "patient_records",
            "reference_id": "DEMO-P001",
            "department": "Internal Medicine",
            "access_scope": "clinical_restricted",
        },
        headers={"X-User-Role": "clinician"},
        content_type="multipart/form-data",
    )
    assert res_pdf.status_code == 201
    doc_id = res_pdf.get_json()["document_id"]
    assert res_pdf.get_json()["page_count"] == 2

    # 2. Upload public-accessible SOP
    txt_bytes = (SAMPLES_DIR / "mri_scanner_maintenance.txt").read_bytes()
    res_txt = test_client.post(
        "/api/upload",
        data={
            "file": (BytesIO(txt_bytes), "mri_scanner_maintenance.txt"),
            "domain": "biomedical_facilities",
            "reference_id": "ASSET-MRI-402",
            "department": "Biomedical Engineering",
            "access_scope": "public",
        },
        headers={"X-User-Role": "biomedical"},
        content_type="multipart/form-data",
    )
    assert res_txt.status_code == 201

    # 3. Search as clinician -> sees DEMO-P001 with exact page citation
    search_res = test_client.get(
        "/api/search?q=follow-up+clinic&domain=patient_records",
        headers={"X-User-Role": "clinician"},
    )
    assert search_res.status_code == 200
    s_json = search_res.get_json()
    assert s_json["total_results"] == 1
    assert s_json["documents"][0]["matched_pages"] == [2]
    assert s_json["documents"][0]["reference_id"] == "DEMO-P001"

    # 4. Role isolation: public role cannot list, search, preview, or download clinical_restricted
    pub_list = test_client.get("/api/documents", headers={"X-User-Role": "public"})
    assert pub_list.status_code == 200
    assert pub_list.get_json()["total"] == 1  # only the public doc

    pub_detail = test_client.get(f"/api/documents/{doc_id}", headers={"X-User-Role": "public"})
    assert pub_detail.status_code == 403

    # 5. Audit log restricted to admin/compliance
    audit_denied = test_client.get("/api/audit", headers={"X-User-Role": "public"})
    assert audit_denied.status_code == 403
    audit_ok = test_client.get("/api/audit", headers={"X-User-Role": "admin"})
    assert audit_ok.status_code == 200
    assert len(audit_ok.get_json()["events"]) >= 3

    # 6. Delete document
    del_res = test_client.delete(f"/api/documents/{doc_id}", headers={"X-User-Role": "admin"})
    assert del_res.status_code == 200
    assert doc_id not in fake_db
    assert len(fake_s3) == 1


def test_patient_records_requires_reference_id(client):
    test_client, _, _, _ = client
    res = test_client.post(
        "/api/upload",
        data={
            "file": (BytesIO(b"synthetic note"), "note.txt"),
            "domain": "patient_records",
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 400


def test_corrupt_pdf_marks_failed_and_cleans_s3(client):
    test_client, fake_db, fake_s3, _ = client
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
    test_client, _, _, _ = client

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
