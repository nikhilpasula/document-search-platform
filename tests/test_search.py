"""Tests for authentication, RBAC, keyword search, page citations, and Flask APIs."""

from io import BytesIO
from pathlib import Path

import pytest

import app as app_module
from services.s3_service import S3ServiceError
from services.search_service import find_matched_pages, generate_snippet, match_keywords, search_documents
from utils.validators import ValidationError

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_documents"


def _login(test_client, username: str, password: str):
    return test_client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )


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

    def fake_list_documents(status_filter=None, include_text=True):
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


def test_health_and_index_render(client, monkeypatch):
    test_client, _, _, _ = client
    res = test_client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert test_client.get("/health?deep=1").status_code == 200

    from services.dynamodb_service import DynamoDBServiceError
    monkeypatch.setattr(app_module, "get_document", lambda _id: (_ for _ in ()).throw(DynamoDBServiceError("down")))
    assert test_client.get("/health?deep=1").status_code == 503

    assert test_client.get("/").status_code == 200
    assert test_client.get("/documents").status_code == 302
    assert test_client.get("/documents/abc").status_code == 302


def test_login_rate_limiting(client):
    test_client, _, _, _ = client
    from services.auth_service import _FAILED_ATTEMPTS
    _FAILED_ATTEMPTS.clear()

    for _ in range(5):
        r = _login(test_client, "admin", "wrong-password")
        assert r.status_code == 401

    blocked = _login(test_client, "admin", "Admin@123")
    assert blocked.status_code == 429
    _FAILED_ATTEMPTS.clear()


def test_unauthenticated_requests_rejected(client):
    test_client, _, _, _ = client
    assert test_client.get("/api/documents").status_code == 401
    assert test_client.get("/api/search?q=cloud").status_code == 401
    assert test_client.get("/api/audit").status_code == 401
    # Spoofing header without session must fail
    assert test_client.get("/api/documents", headers={"X-User-Role": "admin"}).status_code == 401


def test_rbac_user_clinician_admin_permissions(client):
    test_client, fake_db, fake_s3, _ = client

    # 1. Clinician logs in and uploads restricted synthetic patient record + public SOP
    assert _login(test_client, "clinician", "Clinic@123").status_code == 200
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
        content_type="multipart/form-data",
    )
    assert res_pdf.status_code == 201
    restricted_id = res_pdf.get_json()["document_id"]

    txt_bytes = (SAMPLES_DIR / "mri_scanner_maintenance.txt").read_bytes()
    res_pub = test_client.post(
        "/api/upload",
        data={
            "file": (BytesIO(txt_bytes), "mri_scanner_maintenance.txt"),
            "domain": "clinical_sops",
            "department": "Operations",
            "access_scope": "internal_staff",
        },
        content_type="multipart/form-data",
    )
    assert res_pub.status_code == 201
    public_id = res_pub.get_json()["document_id"]

    # Clinician can search restricted record with exact page citation
    s_clin = test_client.get("/api/search?q=follow-up+clinic").get_json()
    assert s_clin["total_results"] == 1
    assert s_clin["documents"][0]["matched_pages"] == [2]

    # Clinician cannot delete or view audit log
    assert test_client.delete(f"/api/documents/{restricted_id}").status_code == 403
    assert test_client.get("/api/audit").status_code == 403

    # 2. Standard User logs in -> sees only internal_staff/public, cannot upload/delete/audit
    assert _login(test_client, "user", "User@123").status_code == 200
    user_list = test_client.get("/api/documents").get_json()
    assert user_list["total"] == 1
    assert user_list["documents"][0]["document_id"] == public_id

    # Direct access to restricted record or spoofing X-User-Role header is blocked
    assert test_client.get(f"/api/documents/{restricted_id}", headers={"X-User-Role": "admin"}).status_code == 403
    assert test_client.post("/api/upload", data={"file": (BytesIO(b"hi"), "hi.txt")}).status_code == 403
    assert test_client.delete(f"/api/documents/{public_id}").status_code == 403
    assert test_client.get("/api/audit").status_code == 403

    # 3. Admin logs in -> sees all, can view audit log and delete
    assert _login(test_client, "admin", "Admin@123").status_code == 200
    assert test_client.get("/api/documents").get_json()["total"] == 2
    assert test_client.get("/api/audit").status_code == 200
    assert test_client.delete(f"/api/documents/{restricted_id}").status_code == 200
    assert restricted_id not in fake_db
    assert len(fake_s3) == 1


def test_patient_records_requires_reference_id(client):
    test_client, _, _, _ = client
    _login(test_client, "admin", "Admin@123")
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
    _login(test_client, "admin", "Admin@123")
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
    _login(test_client, "admin", "Admin@123")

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
