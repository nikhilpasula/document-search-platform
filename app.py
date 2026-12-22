"""Flask application entrypoint for CampusSearch Academic Document Portal."""

from datetime import datetime, timezone
import hashlib
import logging
import time
import uuid

from flask import Flask, g, jsonify, redirect, render_template, request, session
from werkzeug.exceptions import RequestEntityTooLarge

from config import Config
from services.auth_service import (
    authenticate_user,
    clear_login_attempts,
    is_login_rate_limited,
    record_failed_login,
    register_user,
)
from services.dynamodb_service import (
    ConflictError,
    DynamoDBServiceError,
    create_document,
    delete_document_record,
    get_document,
    get_user_record,
    list_audit_logs,
    list_documents,
    list_user_records,
    log_audit_event,
    update_document,
    update_user_record,
)
from services.s3_service import (
    S3ServiceError,
    build_s3_key,
    delete_document,
    generate_download_url,
    upload_document,
)
from services.search_service import search_documents
from services.text_extractor import TextExtractionError, extract_document
from utils.validators import (
    BRANCHES,
    DOCUMENT_CATEGORIES,
    PUBLICATION_STATUSES,
    SUBJECTS,
    VALID_ROLES,
    ValidationError,
    can_view_document,
    validate_academic_metadata,
    validate_dynamodb_item_size,
    validate_extracted_text_size,
    validate_upload_file,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _current_user():
    username = session.get("username")
    role = str(session.get("role") or "").upper()
    if not username or role not in VALID_ROLES:
        return None
    return {
        "username": username,
        "display_name": session.get("display_name", username),
        "role": role,
    }


def _require_auth():
    user = _current_user()
    if not user:
        return None, (jsonify({"error": "Authentication required. Please sign in."}), 401)
    return user, None


def _serialize_document(doc: dict, include_pages: bool = False, include_s3: bool = False) -> dict:
    """Convert a DynamoDB item into a JSON-safe dictionary."""
    raw_pages = doc.get("pages") or []
    payload = {
        "document_id": doc.get("document_id", ""),
        "schema_version": int(doc.get("schema_version", 1)),
        "title": doc.get("title") or doc.get("filename", ""),
        "filename": doc.get("filename", ""),
        "file_type": doc.get("file_type", ""),
        "file_size": int(doc.get("file_size", 0)),
        "sha256": doc.get("sha256", ""),
        "branch": doc.get("branch", "CSE"),
        "semester": int(doc.get("semester", 5)),
        "subject_code": doc.get("subject_code", "CN"),
        "subject_name": doc.get("subject_name", "Computer Networks"),
        "document_category": doc.get("document_category", "LECTURE_NOTES"),
        "academic_year": doc.get("academic_year", "2025-2026"),
        "unit": int(doc["unit"]) if doc.get("unit") is not None else None,
        "tags": doc.get("tags") or [],
        "page_count": int(doc.get("page_count", 0)),
        "blank_pages": int(doc.get("blank_pages", 0)),
        "extraction_status": doc.get("extraction_status", "COMPLETED"),
        "publication_status": doc.get("publication_status", "PUBLISHED"),
        "uploaded_by": doc.get("uploaded_by", ""),
        "uploaded_at": doc.get("uploaded_at", ""),
        "updated_at": doc.get("updated_at", doc.get("uploaded_at", "")),
        "reviewed_by": doc.get("reviewed_by", ""),
        "reviewed_at": doc.get("reviewed_at", ""),
        "review_reason": doc.get("review_reason", ""),
        "revision": int(doc.get("revision", 1)),
    }
    if include_s3 and doc.get("s3_key"):
        payload["s3_key"] = doc["s3_key"]
    if doc.get("error_message"):
        payload["error_message"] = doc["error_message"]
    if include_pages:
        payload["pages"] = [
            {
                "page_no": int(p["page_no"]) if p.get("page_no") is not None else None,
                "text": p.get("text", ""),
            }
            for p in raw_pages
        ]
    return payload


def create_app() -> Flask:
    """Application factory for Flask & Gunicorn."""
    app = Flask(__name__)
    app.config.from_object(Config)

    @app.before_request
    def start_timer():
        g.start_time = time.monotonic()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if hasattr(g, "start_time") and not request.path.startswith("/static/"):
            elapsed_ms = round((time.monotonic() - g.start_time) * 1000, 1)
            logger.info("%s %s -> %s (%.1f ms)", request.method, request.path, response.status_code, elapsed_ms)
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        max_mb = Config.MAX_FILE_SIZE_BYTES // (1024 * 1024)
        return (
            jsonify({"success": False, "error": f"File exceeds the maximum allowed size of {max_mb} MiB."}),
            413,
        )

    @app.errorhandler(500)
    def handle_internal_error(_err):
        return jsonify({"success": False, "error": "An unexpected server error occurred."}), 500

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/documents")
    def documents_page():
        return redirect("/#/library", code=302)

    @app.get("/documents/<document_id>")
    def document_details_page(document_id: str):
        return redirect("/#/library", code=302)

    @app.get("/health")
    def health():
        if request.args.get("deep") == "1":
            try:
                get_document("__healthcheck__")
                return jsonify({"status": "ok", "dynamodb": "connected"}), 200
            except DynamoDBServiceError:
                return jsonify({"status": "degraded", "dynamodb": "unreachable"}), 503
        return jsonify({"status": "ok"}), 200

    # ─── Authentication ───────────────────────────────────────────────────
    @app.post("/api/auth/login")
    def api_login():
        client_key = request.remote_addr or "unknown"
        if is_login_rate_limited(client_key):
            return jsonify({"error": "Too many failed login attempts. Please wait a minute and try again."}), 429

        data = request.get_json(silent=True) or {}
        user = authenticate_user(data.get("username", ""), data.get("password", ""))
        if not user:
            record_failed_login(client_key)
            return jsonify({"error": "Invalid username or password."}), 401

        clear_login_attempts(client_key)
        session.clear()
        session["username"] = user["username"]
        session["display_name"] = user["display_name"]
        session["role"] = user["role"]
        log_audit_event("LOGIN", user["role"], target_name=user["username"])
        return jsonify({"user": user}), 200

    @app.post("/api/auth/register")
    def api_register():
        data = request.get_json(silent=True) or {}
        try:
            user = register_user(
                username=data.get("username", ""),
                password=data.get("password", ""),
                display_name=data.get("display_name", ""),
                role=data.get("role", "STUDENT"),
            )
            session.clear()
            session["username"] = user["username"]
            session["display_name"] = user["display_name"]
            session["role"] = user["role"]
            log_audit_event("REGISTER", user["role"], target_name=user["username"])
            return jsonify({"user": user}), 201
        except ValidationError as exc:
            return jsonify({"error": exc.message}), exc.status_code
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409
        except DynamoDBServiceError:
            logger.exception("Failed to register user in DynamoDB")
            return jsonify({"error": "Unable to create account right now."}), 503

    @app.post("/api/auth/logout")
    def api_logout():
        user = _current_user()
        if user:
            log_audit_event("LOGOUT", user["role"], target_name=user["username"])
        session.clear()
        return jsonify({"success": True}), 200

    @app.get("/api/auth/me")
    def api_me():
        user = _current_user()
        if not user:
            return jsonify({"authenticated": False, "user": None}), 200
        return jsonify({"authenticated": True, "user": user}), 200

    @app.get("/api/metadata/options")
    def api_metadata_options():
        return (
            jsonify(
                {
                    "branches": BRANCHES,
                    "subjects": SUBJECTS,
                    "categories": DOCUMENT_CATEGORIES,
                    "publication_statuses": sorted(PUBLICATION_STATUSES),
                }
            ),
            200,
        )

    # ─── Document Upload & Ingestion ──────────────────────────────────────
    @app.post("/api/upload")
    @app.post("/api/documents")
    def api_upload():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        if role not in VALID_ROLES:
            return jsonify({"success": False, "error": "Unauthorized role."}), 403

        if "file" not in request.files:
            return jsonify({"success": False, "error": "No file part in request."}), 400

        uploaded_file = request.files["file"]
        file_bytes = uploaded_file.read()

        try:
            sanitized_name, file_type, file_size = validate_upload_file(
                uploaded_file.filename or "", file_bytes
            )
            meta = validate_academic_metadata(request.form, fallback_filename=sanitized_name)
        except ValidationError as exc:
            return jsonify({"success": False, "error": exc.message}), exc.status_code

        document_id = str(uuid.uuid4())
        now = _utc_now()
        s3_key = build_s3_key(document_id, sanitized_name)
        sha256_hex = hashlib.sha256(file_bytes).hexdigest()
        CONTENT_TYPES = {
            "pdf": "application/pdf",
            "txt": "text/plain; charset=utf-8",
            "md": "text/markdown; charset=utf-8",
            "csv": "text/csv; charset=utf-8",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        }
        content_type = CONTENT_TYPES.get(file_type, "application/octet-stream")

        try:
            existing_docs = list_documents(include_pages=False)
            for existing in existing_docs:
                if (
                    existing.get("extraction_status") == "COMPLETED"
                    and existing.get("sha256") == sha256_hex
                    and can_view_document(user, existing)
                ):
                    dup_name = existing.get("title") or existing.get("filename") or sanitized_name
                    return (
                        jsonify(
                            {
                                "success": False,
                                "error": f"Duplicate file rejected: '{dup_name}' with identical content already exists.",
                            }
                        ),
                        409,
                    )
        except DynamoDBServiceError:
            logger.exception("Failed to check duplicate documents")
            return jsonify({"success": False, "error": "Temporary AWS database error. Please try again."}), 503

        initial_pub_status = "PRIVATE" if role == "STUDENT" else "PUBLISHED"
        initial_record = {
            "document_id": document_id,
            "schema_version": 1,
            "filename": sanitized_name,
            "s3_key": s3_key,
            "file_type": file_type,
            "file_size": file_size,
            "sha256": sha256_hex,
            "extraction_status": "PROCESSING",
            "publication_status": initial_pub_status,
            "uploaded_by": user["username"],
            "uploaded_at": now,
            "updated_at": now,
            "revision": 1,
            **meta,
        }

        record_created = False
        s3_uploaded = False

        try:
            create_document(initial_record)
            record_created = True

            extracted = extract_document(file_bytes, file_type)
            pages = extracted["pages"]
            page_count = int(extracted["page_count"])
            blank_pages = int(extracted.get("blank_pages", 0))

            validate_extracted_text_size(pages)
            completed_item = {
                **initial_record,
                "pages": pages,
                "page_count": page_count,
                "blank_pages": blank_pages,
                "extraction_status": "COMPLETED",
            }
            validate_dynamodb_item_size(completed_item)

            upload_document(file_bytes, s3_key, content_type=content_type)
            s3_uploaded = True

            update_document(
                document_id,
                {
                    "pages": pages,
                    "page_count": page_count,
                    "blank_pages": blank_pages,
                    "extraction_status": "COMPLETED",
                    "updated_at": _utc_now(),
                },
            )

            log_audit_event(
                "UPLOAD",
                role,
                target_id=document_id,
                target_name=meta["title"],
                details=f"user={user['username']}, subject={meta['subject_code']}, cat={meta['document_category']}",
            )

            upload_msg = (
                "Personal document uploaded and ready to search."
                if initial_pub_status == "PRIVATE"
                else "Document uploaded and published to Academic Library."
            )
            return (
                jsonify(
                    {
                        "success": True,
                        "message": upload_msg,
                        "document_id": document_id,
                        "title": meta["title"],
                        "filename": sanitized_name,
                        "extraction_status": "COMPLETED",
                        "publication_status": initial_pub_status,
                        "page_count": page_count,
                    }
                ),
                201,
            )

        except (TextExtractionError, ValidationError) as exc:
            err_msg = getattr(exc, "message", str(exc))
            status_code = getattr(exc, "status_code", 422)
            _mark_failed_and_cleanup(document_id, s3_key, err_msg, record_created, s3_uploaded)
            return (
                jsonify(
                    {
                        "success": False,
                        "error": err_msg,
                        "document_id": document_id,
                        "extraction_status": "FAILED",
                    }
                ),
                status_code,
            )

        except (S3ServiceError, DynamoDBServiceError) as exc:
            logger.exception("AWS service failure during upload")
            err_msg = "Temporary AWS storage or database error. Please try again."
            _mark_failed_and_cleanup(document_id, s3_key, str(exc), record_created, s3_uploaded)
            return jsonify({"success": False, "error": err_msg}), 503

        except Exception:
            logger.exception("Unexpected failure during upload")
            _mark_failed_and_cleanup(document_id, s3_key, "Unexpected processing error", record_created, s3_uploaded)
            return jsonify({"success": False, "error": "Failed to process document."}), 500

    # ─── List, Detail, Search, Download ───────────────────────────────────
    @app.get("/api/documents")
    def api_list_documents():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        try:
            docs = list_documents(include_pages=False)
            authorized = [doc for doc in docs if can_view_document(user, doc)]
            is_admin = user["role"] == "ADMIN"
            serialized = [_serialize_document(doc, include_s3=is_admin) for doc in authorized]
            return (
                jsonify(
                    {
                        "role": user["role"],
                        "total": len(serialized),
                        "published": sum(1 for d in serialized if d["publication_status"] == "PUBLISHED"),
                        "pending_review": sum(1 for d in serialized if d["publication_status"] == "PENDING_REVIEW"),
                        "failed": sum(1 for d in serialized if d["extraction_status"] == "FAILED"),
                        "documents": serialized,
                    }
                ),
                200,
            )
        except DynamoDBServiceError:
            logger.exception("Failed to list documents")
            return jsonify({"error": "Unable to retrieve documents from database."}), 503

    @app.get("/api/documents/<document_id>")
    def api_get_document(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        try:
            doc = get_document(document_id)
            if not doc or not can_view_document(user, doc):
                return jsonify({"error": "Document not found."}), 404
            log_audit_event("PREVIEW", user["role"], target_id=document_id, target_name=doc.get("title", ""))
            return jsonify(_serialize_document(doc, include_pages=True, include_s3=(user["role"] == "ADMIN"))), 200
        except DynamoDBServiceError:
            logger.exception("Failed to retrieve document %s", document_id)
            return jsonify({"error": "Unable to retrieve document details."}), 503

    @app.get("/api/search")
    def api_search():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        query = request.args.get("q", "")
        filters = {
            "file_type": request.args.get("type", ""),
            "branch": request.args.get("branch", ""),
            "semester": request.args.get("semester", ""),
            "subject_code": request.args.get("subject_code", ""),
            "document_category": request.args.get("document_category", ""),
            "academic_year": request.args.get("academic_year", ""),
            "unit": request.args.get("unit", ""),
        }
        try:
            page = int(request.args.get("page", 1))
        except ValueError:
            page = 1

        try:
            results = search_documents(query, filters=filters, user=user, page=page)
            log_audit_event(
                "SEARCH",
                user["role"],
                details=f"user={user['username']}, results={results['total_results']}",
            )
            return jsonify(results), 200
        except ValidationError as exc:
            return jsonify({"error": exc.message}), exc.status_code
        except DynamoDBServiceError:
            logger.exception("Search failed due to DynamoDB error")
            return jsonify({"error": "Search service is temporarily unavailable."}), 503

    @app.get("/api/documents/<document_id>/download")
    def api_download_document(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        try:
            doc = get_document(document_id)
            if not doc or not can_view_document(user, doc):
                return jsonify({"error": "Document not found."}), 404

            s3_key = doc.get("s3_key")
            if not s3_key:
                return jsonify({"error": "Original file reference is missing."}), 404

            url = generate_download_url(s3_key, filename=doc.get("filename", ""))
            log_audit_event("DOWNLOAD", user["role"], target_id=document_id, target_name=doc.get("filename", ""))
            if request.args.get("format") == "json":
                return jsonify({"download_url": url}), 200
            return redirect(url, code=302)
        except (DynamoDBServiceError, S3ServiceError):
            logger.exception("Failed to generate download URL for %s", document_id)
            return jsonify({"error": "Unable to generate download link."}), 503

    # ─── Moderation & Metadata Lifecycle ──────────────────────────────────
    @app.patch("/api/documents/<document_id>/metadata")
    def api_update_metadata(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        try:
            doc = get_document(document_id)
            if not doc or not can_view_document(user, doc):
                return jsonify({"error": "Document not found."}), 404

            is_admin = user["role"] == "ADMIN"
            is_owner = doc.get("uploaded_by") == user["username"]
            pub_status = doc.get("publication_status")
            if not is_admin and not (is_owner and pub_status in {"PENDING_REVIEW", "RETURNED"}):
                return jsonify({"error": "Only the owner of a pending/returned document or Admin can edit metadata."}), 403

            body = request.get_json(silent=True) or {}
            meta = validate_academic_metadata(body, fallback_filename=doc.get("filename", ""))
            expected_rev = body.get("revision", doc.get("revision", 1))
            updated = update_document(
                document_id,
                {**meta, "updated_at": _utc_now()},
                expected_revision=int(expected_rev),
            )
            return jsonify(_serialize_document(updated, include_s3=is_admin)), 200
        except ValidationError as exc:
            return jsonify({"error": exc.message}), exc.status_code
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409
        except DynamoDBServiceError:
            return jsonify({"error": "Unable to update metadata."}), 503

    @app.post("/api/documents/<document_id>/resubmit")
    def api_resubmit(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        try:
            doc = get_document(document_id)
            if not doc or not can_view_document(user, doc):
                return jsonify({"error": "Document not found."}), 404
            if doc.get("uploaded_by") != user["username"] and user["role"] != "ADMIN":
                return jsonify({"error": "Only the owner can resubmit this document."}), 403
            if doc.get("publication_status") != "RETURNED":
                return jsonify({"error": "Only RETURNED documents can be resubmitted."}), 409

            body = request.get_json(silent=True) or {}
            expected_rev = body.get("revision", doc.get("revision", 1))
            updated = update_document(
                document_id,
                {"publication_status": "PENDING_REVIEW", "review_reason": "", "updated_at": _utc_now()},
                expected_revision=int(expected_rev),
            )
            log_audit_event("RESUBMIT", user["role"], target_id=document_id, target_name=doc.get("title", ""))
            return jsonify(_serialize_document(updated)), 200
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409
        except DynamoDBServiceError:
            return jsonify({"error": "Unable to resubmit document."}), 503

    @app.post("/api/documents/<document_id>/publish")
    def api_publish(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp
        if user["role"] != "ADMIN":
            return jsonify({"error": "Only Administrators can publish documents."}), 403

        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            if doc.get("extraction_status") != "COMPLETED":
                return jsonify({"error": "Cannot publish a document whose extraction is not COMPLETED."}), 409
            if doc.get("publication_status") not in {"PENDING_REVIEW", "RETURNED", "ARCHIVED"}:
                return jsonify({"error": "Document is already published."}), 409

            body = request.get_json(silent=True) or {}
            expected_rev = body.get("revision", doc.get("revision", 1))
            now = _utc_now()
            updated = update_document(
                document_id,
                {
                    "publication_status": "PUBLISHED",
                    "reviewed_by": user["username"],
                    "reviewed_at": now,
                    "review_reason": "",
                    "updated_at": now,
                },
                expected_revision=int(expected_rev),
            )
            log_audit_event("PUBLISH", user["role"], target_id=document_id, target_name=doc.get("title", ""))
            return jsonify(_serialize_document(updated, include_s3=True)), 200
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409
        except DynamoDBServiceError:
            return jsonify({"error": "Unable to publish document."}), 503

    @app.post("/api/documents/<document_id>/return")
    def api_return(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp
        if user["role"] != "ADMIN":
            return jsonify({"error": "Only Administrators can return documents."}), 403

        body = request.get_json(silent=True) or {}
        reason = str(body.get("reason") or "").strip()
        if not reason:
            return jsonify({"error": "A review reason is required when returning a document."}), 400

        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            if doc.get("publication_status") != "PENDING_REVIEW":
                return jsonify({"error": "Only PENDING_REVIEW documents can be returned."}), 409

            expected_rev = body.get("revision", doc.get("revision", 1))
            now = _utc_now()
            updated = update_document(
                document_id,
                {
                    "publication_status": "RETURNED",
                    "reviewed_by": user["username"],
                    "reviewed_at": now,
                    "review_reason": reason[:300],
                    "updated_at": now,
                },
                expected_revision=int(expected_rev),
            )
            log_audit_event("RETURN", user["role"], target_id=document_id, target_name=doc.get("title", ""), details=reason[:120])
            return jsonify(_serialize_document(updated, include_s3=True)), 200
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409
        except DynamoDBServiceError:
            return jsonify({"error": "Unable to return document."}), 503

    @app.post("/api/documents/<document_id>/archive")
    def api_archive(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp
        if user["role"] != "ADMIN":
            return jsonify({"error": "Only Administrators can archive documents."}), 403

        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            if doc.get("publication_status") != "PUBLISHED":
                return jsonify({"error": "Only PUBLISHED documents can be archived."}), 409

            body = request.get_json(silent=True) or {}
            expected_rev = body.get("revision", doc.get("revision", 1))
            now = _utc_now()
            updated = update_document(
                document_id,
                {
                    "publication_status": "ARCHIVED",
                    "reviewed_by": user["username"],
                    "reviewed_at": now,
                    "updated_at": now,
                },
                expected_revision=int(expected_rev),
            )
            log_audit_event("ARCHIVE", user["role"], target_id=document_id, target_name=doc.get("title", ""))
            return jsonify(_serialize_document(updated, include_s3=True)), 200
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409
        except DynamoDBServiceError:
            return jsonify({"error": "Unable to archive document."}), 503

    @app.delete("/api/documents/<document_id>")
    def api_delete_document(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            is_own_private = (
                doc.get("publication_status") == "PRIVATE"
                and doc.get("uploaded_by") == user["username"]
            )
            if user["role"] != "ADMIN" and not is_own_private:
                return jsonify({"error": "Only Administrators (or owners of private files) can delete documents."}), 403
            s3_key = doc.get("s3_key")
            delete_document_record(document_id)
            if s3_key:
                try:
                    delete_document(s3_key)
                except S3ServiceError:
                    logger.warning("Failed to delete S3 object %s", s3_key)
            log_audit_event("DELETE", user["role"], target_id=document_id, target_name=doc.get("title", ""))
            return jsonify({"success": True, "document_id": document_id}), 200
        except DynamoDBServiceError as exc:
            msg = str(exc)
            status = 403 if "Permission denied" in msg else 503
            return jsonify({"error": msg if status == 403 else "Unable to delete document."}), status

    @app.get("/api/audit")
    def api_audit_logs():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp
        if user["role"] != "ADMIN":
            return jsonify({"error": "Audit log is restricted to Administrators."}), 403
        try:
            events = list_audit_logs(limit=60)
            return jsonify({"events": events}), 200
        except DynamoDBServiceError:
            logger.exception("Failed to list audit logs")
            return jsonify({"error": "Unable to load audit logs."}), 503

    @app.get("/api/admin/users")
    def api_admin_list_users():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp
        if user["role"] != "ADMIN":
            return jsonify({"error": "User management is restricted to Administrators."}), 403
        try:
            users = list_user_records()
            return jsonify({"users": users}), 200
        except DynamoDBServiceError:
            logger.exception("Failed to list users")
            return jsonify({"error": "Unable to load registered users."}), 503

    @app.patch("/api/admin/users/<username>")
    def api_admin_update_user(username: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp
        if user["role"] != "ADMIN":
            return jsonify({"error": "User management is restricted to Administrators."}), 403

        body = request.get_json(silent=True) or {}
        updates = {}
        if "active" in body:
            updates["active"] = bool(body["active"])
        if "role" in body:
            new_role = str(body["role"]).strip().upper()
            if new_role not in VALID_ROLES:
                return jsonify({"error": "Invalid role."}), 400
            updates["role"] = new_role
        if not updates:
            return jsonify({"error": "No valid user updates provided."}), 400

        try:
            existing = get_user_record(username)
            if not existing:
                return jsonify({"error": "Registered user not found."}), 404
            updated = update_user_record(username, updates)
            log_audit_event(
                "USER_UPDATE",
                user["role"],
                target_name=username,
                details=", ".join(f"{k}={v}" for k, v in updates.items()),
            )
            return jsonify(
                {
                    "username": updated.get("username", username),
                    "display_name": updated.get("display_name", ""),
                    "role": updated.get("role", ""),
                    "active": bool(updated.get("active", True)),
                }
            ), 200
        except DynamoDBServiceError:
            return jsonify({"error": "Unable to update user."}), 503

    return app


def _mark_failed_and_cleanup(
    document_id: str,
    s3_key: str,
    error_message: str,
    record_created: bool,
    s3_uploaded: bool,
) -> None:
    if s3_uploaded:
        try:
            delete_document(s3_key)
        except S3ServiceError:
            logger.warning("Failed to clean up S3 object %s after error", s3_key)
    if record_created:
        try:
            update_document(
                document_id,
                {"extraction_status": "FAILED", "error_message": error_message[:500], "updated_at": _utc_now()},
            )
        except (DynamoDBServiceError, ConflictError):
            logger.warning("Failed to mark document %s as FAILED", document_id)


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=Config.DEBUG)
