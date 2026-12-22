"""Tests for CampusSearch authentication, moderation workflow, ranking, and APIs."""

from io import BytesIO
from pathlib import Path

import pytest

import app as app_module
from services.dynamodb_service import ConflictError, DynamoDBServiceError
from services.s3_service import S3ServiceError
from services.search_service import generate_snippet, match_keywords, search_documents
from utils.validators import ValidationError

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_documents"


def _login(test_client, username: str, password: str):
    return test_client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )


def test_match_keywords_case_insensitive_and():
    text = "TCP congestion control uses slow start."
    assert match_keywords(text, ["tcp", "congestion"]) is True
    assert match_keywords(text, ["SLOW", "START"]) is True
    assert match_keywords(text, ["tcp", "blockchain"]) is False


def test_generate_snippet_centers_around_match():
    long_text = ("A" * 120) + " TCP congestion control uses slow start " + ("B" * 120)
    snippet = generate_snippet(long_text, ["congestion"], window=80)
    assert "congestion" in snippet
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
    fake_users = {}

    def fake_create_document(metadata):
        fake_db[metadata["document_id"]] = dict(metadata)
        return metadata

    def fake_update_document(doc_id, data, expected_revision=None):
        doc = fake_db[doc_id]
        if expected_revision is not None and doc.get("revision") != expected_revision:
            raise ConflictError("Revision mismatch")
        doc.update(data)
        if expected_revision is not None:
            doc["revision"] = doc.get("revision", 1) + 1
        return doc

    def fake_get_document(doc_id):
        return fake_db.get(doc_id)

    def fake_list_documents(include_pages=True):
        items = list(fake_db.values())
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
                "timestamp": "2026-12-22T12:00:00Z",
            }
        )

    def fake_create_user(user_data):
        u = user_data["username"].strip().lower()
        if u in fake_users:
            raise ConflictError("Username is already taken.")
        rec = {**user_data, "username": u, "created_at": "2026-12-22T13:45:00Z"}
        fake_users[u] = rec
        return rec

    def fake_get_user(username):
        return fake_users.get((username or "").strip().lower())

    def fake_list_users():
        return list(fake_users.values())

    def fake_update_user(username, updates):
        u = (username or "").strip().lower()
        fake_users[u].update(updates)
        return fake_users[u]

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
    monkeypatch.setattr("services.auth_service.create_user_record", fake_create_user)
    monkeypatch.setattr("services.auth_service.get_user_record", fake_get_user)
    monkeypatch.setattr(app_module, "get_user_record", fake_get_user)
    monkeypatch.setattr(app_module, "list_user_records", fake_list_users)
    monkeypatch.setattr(app_module, "update_user_record", fake_update_user)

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

    monkeypatch.setattr(app_module, "get_document", lambda _id: (_ for _ in ()).throw(DynamoDBServiceError("down")))
    assert test_client.get("/health?deep=1").status_code == 503
    assert test_client.get("/").status_code == 200
    assert test_client.get("/documents").status_code == 302


def test_unauthenticated_and_rate_limiting(client):
    test_client, _, _, _ = client
    assert test_client.get("/api/documents").status_code == 401
    assert test_client.get("/api/search?q=tcp").status_code == 401
    assert test_client.get("/api/audit").status_code == 401

    from services.auth_service import _FAILED_ATTEMPTS
    _FAILED_ATTEMPTS.clear()
    for _ in range(5):
        assert _login(test_client, "admin", "wrong").status_code == 401
    assert _login(test_client, "admin", "Admin@123").status_code == 429
    _FAILED_ATTEMPTS.clear()


def test_campussearch_upload_moderation_search_and_isolation(client):
    test_client, fake_db, fake_s3, _ = client

    # 1. Student uploads a personal PRIVATE note -> searchable immediately by that student only
    assert _login(test_client, "student", "Student@123").status_code == 200
    priv_res = test_client.post(
        "/api/upload",
        data={
            "file": (BytesIO(b"My personal Bellman-Ford study notes"), "my_notes.txt"),
            "title": "My Personal CN Notes",
            "branch": "CSE",
            "semester": "5",
            "subject_code": "CN",
            "document_category": "LECTURE_NOTES",
            "academic_year": "2025-2026",
        },
        content_type="multipart/form-data",
    )
    assert priv_res.status_code == 201
    priv_id = priv_res.get_json()["document_id"]
    assert priv_res.get_json()["publication_status"] == "PRIVATE"
    assert test_client.get("/api/search?q=Bellman-Ford").get_json()["total_results"] == 1

    # Another user/faculty cannot see student's PRIVATE file
    assert _login(test_client, "faculty2", "Faculty@123").status_code == 200
    assert test_client.get(f"/api/documents/{priv_id}").status_code == 404
    assert test_client.get("/api/search?q=Bellman-Ford").get_json()["total_results"] == 0

    # Student can delete their own PRIVATE file
    assert _login(test_client, "student", "Student@123").status_code == 200
    assert test_client.delete(f"/api/documents/{priv_id}").status_code == 200

    # 2. Faculty uploads CN Unit IV PDF -> starts in PENDING_REVIEW
    assert _login(test_client, "faculty", "Faculty@123").status_code == 200
    pdf_bytes = (SAMPLES_DIR / "cn_unit4_tcp_congestion.pdf").read_bytes()
    res_up = test_client.post(
        "/api/upload",
        data={
            "file": (BytesIO(pdf_bytes), "cn_unit4_tcp_congestion.pdf"),
            "title": "Computer Networks Unit IV Notes",
            "branch": "CSE",
            "semester": "5",
            "subject_code": "CN",
            "document_category": "LECTURE_NOTES",
            "academic_year": "2025-2026",
            "unit": "4",
            "tags": "TCP, congestion control",
        },
        content_type="multipart/form-data",
    )
    assert res_up.status_code == 201
    doc_id = res_up.get_json()["document_id"]
    assert res_up.get_json()["publication_status"] == "PENDING_REVIEW"
    assert res_up.get_json()["page_count"] == 2

    # Another faculty cannot see faculty1's unpublished upload (returns 404 to avoid leakage)
    assert _login(test_client, "faculty2", "Faculty@123").status_code == 200
    assert test_client.get(f"/api/documents/{doc_id}").status_code == 404

    # Student cannot see pending upload
    assert _login(test_client, "student", "Student@123").status_code == 200
    assert test_client.get(f"/api/documents/{doc_id}").status_code == 404
    assert test_client.get("/api/search?q=TCP+congestion+control").get_json()["total_results"] == 0

    # 3. Admin returns with reason -> Faculty resubmits -> Admin publishes
    assert _login(test_client, "admin", "Admin@123").status_code == 200
    ret = test_client.post(f"/api/documents/{doc_id}/return", json={"reason": "Verify unit number", "revision": 1})
    assert ret.status_code == 200
    assert ret.get_json()["publication_status"] == "RETURNED"

    assert _login(test_client, "faculty", "Faculty@123").status_code == 200
    resub = test_client.post(f"/api/documents/{doc_id}/resubmit", json={"revision": 2})
    assert resub.status_code == 200
    assert resub.get_json()["publication_status"] == "PENDING_REVIEW"

    assert _login(test_client, "admin", "Admin@123").status_code == 200
    pub = test_client.post(f"/api/documents/{doc_id}/publish", json={"revision": 3})
    assert pub.status_code == 200
    assert pub.get_json()["publication_status"] == "PUBLISHED"

    # 4. Student searches published document -> gets exact Page 1 excerpt + cross-page check
    assert _login(test_client, "student", "Student@123").status_code == 200
    s_res = test_client.get("/api/search?q=TCP+congestion+control&subject_code=CN&academic_year=2025-2026")
    assert s_res.status_code == 200
    s_json = s_res.get_json()
    assert s_json["total_results"] == 1
    assert s_json["documents"][0]["match_type"] == "content"
    assert s_json["documents"][0]["excerpts"][0]["page_no"] == 1

    # Cross-page search: "ssthresh" (page 1) + "rwnd" (page 2)
    cp = test_client.get("/api/search?q=ssthresh+rwnd").get_json()
    assert cp["total_results"] == 1
    assert cp["documents"][0]["cross_page"] is True

    # 5. Admin archives -> student loses access
    assert _login(test_client, "admin", "Admin@123").status_code == 200
    assert test_client.post(f"/api/documents/{doc_id}/archive", json={"revision": 4}).status_code == 200

    assert _login(test_client, "student", "Student@123").status_code == 200
    assert test_client.get("/api/search?q=TCP+congestion+control").get_json()["total_results"] == 0


def test_corrupt_pdf_cannot_be_published(client):
    test_client, fake_db, fake_s3, _ = client
    _login(test_client, "admin", "Admin@123")
    res = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(b"%PDF-1.4\nbroken"), "broken.pdf"), "title": "Broken"},
        content_type="multipart/form-data",
    )
    assert res.status_code == 422
    doc_id = res.get_json()["document_id"]
    assert fake_db[doc_id]["extraction_status"] == "FAILED"
    assert len(fake_s3) == 0
    assert test_client.post(f"/api/documents/{doc_id}/publish", json={"revision": 1}).status_code == 409


def test_aws_outage_handled_gracefully(client, monkeypatch):
    test_client, _, _, _ = client
    _login(test_client, "admin", "Admin@123")

    def fail_s3(*_args, **_kwargs):
        raise S3ServiceError("Connection timeout")

    monkeypatch.setattr(app_module, "upload_document", fail_s3)
    res = test_client.post(
        "/api/upload",
        data={"file": (BytesIO(b"hello world"), "hello.txt"), "title": "Hello"},
        content_type="multipart/form-data",
    )
    assert res.status_code == 503
    assert "Connection timeout" not in res.get_json()["error"]


def test_real_account_creation_and_admin_user_management(client):
    test_client, _, _, _ = client

    # Cannot self-register as ADMIN or with weak passwords (missing digit/special)
    assert test_client.post(
        "/api/auth/register",
        json={"username": "hacker", "password": "Password@123", "display_name": "Hacker", "role": "ADMIN"},
    ).status_code == 403
    assert test_client.post(
        "/api/auth/register",
        json={"username": "nikhil@gmail.com", "password": "short", "display_name": "Nikhil", "role": "STUDENT"},
    ).status_code == 400
    assert test_client.post(
        "/api/auth/register",
        json={"username": "nikhil@gmail.com", "password": "PasswordOnly", "display_name": "Nikhil", "role": "STUDENT"},
    ).status_code == 400
    assert test_client.post(
        "/api/auth/register",
        json={"username": "nikhil@gmail.com", "password": "Password123", "display_name": "Nikhil", "role": "STUDENT"},
    ).status_code == 400

    # Valid STUDENT registration with Gmail succeeds & signs in
    reg = test_client.post(
        "/api/auth/register",
        json={"username": "nikhil@gmail.com", "password": "MyPassword@123", "display_name": "Nikhil Pasula", "role": "STUDENT"},
    )
    assert reg.status_code == 201
    assert reg.get_json()["user"]["role"] == "STUDENT"

    # Duplicate email/username rejected
    assert test_client.post(
        "/api/auth/register",
        json={"username": "nikhil@gmail.com", "password": "MyPassword@123", "display_name": "Dup", "role": "STUDENT"},
    ).status_code == 409

    # Student cannot access admin users endpoint
    assert test_client.get("/api/admin/users").status_code == 403

    # Sign out and sign back in with new Gmail account
    test_client.post("/api/auth/logout")
    assert _login(test_client, "nikhil@gmail.com", "MyPassword@123").status_code == 200

    # Admin lists users and disables nikhil@gmail.com
    assert _login(test_client, "admin", "Admin@123").status_code == 200
    users_res = test_client.get("/api/admin/users")
    assert users_res.status_code == 200
    assert len(users_res.get_json()["users"]) == 1

    dis = test_client.patch("/api/admin/users/nikhil@gmail.com", json={"active": False})
    assert dis.status_code == 200
    assert dis.get_json()["active"] is False

    # Disabled user cannot sign in
    test_client.post("/api/auth/logout")
    assert _login(test_client, "nikhil@gmail.com", "MyPassword@123").status_code == 401
