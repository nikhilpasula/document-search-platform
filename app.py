"""Flask application entrypoint for DocSearch Healthcare Portal."""

from datetime import datetime, timezone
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
)
from services.dynamodb_service import (
    DynamoDBServiceError,
    create_document,
    delete_document_record,
    get_document,
    list_audit_logs,
    list_documents,
    log_audit_event,
    update_document,
)
from services.s3_service import (
    S3ServiceError,
    build_s3_key,
    delete_document,
    generate_download_url,
    upload_document,
)
from services.search_service import search_documents
from services.text_extractor import TextExtractionError, extract_text_and_pages
from utils.text_cleaner import clean_text, normalize_text
from utils.validators import (
    ACCESS_SCOPES,
    HEALTHCARE_DOMAINS,
    LIFECYCLE_STATUSES,
    ROLE_PERMISSIONS,
    ValidationError,
    is_authorized,
    validate_dynamodb_item_size,
    validate_extracted_text_size,
    validate_healthcare_metadata,
    validate_upload_file,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _current_user():
    """Return the authenticated user dictionary from the signed session, or None."""
    username = session.get("username")
    role = session.get("role")
    if not username or role not in ROLE_PERMISSIONS:
        return None
    return {
        "username": username,
        "display_name": session.get("display_name", username),
        "role": role,
    }


def _require_auth():
    """Return (user, None) or (None, 401 JSON response)."""
    user = _current_user()
    if not user:
        return None, (
            jsonify({"error": "Authentication required. Please sign in."}),
            401,
        )
    return user, None


def _serialize_document(doc: dict, include_text: bool = False) -> dict:
    """Convert a DynamoDB item into a JSON-safe dictionary."""
    raw_pages = doc.get("pages") or []
    payload = {
        "document_id": doc.get("document_id", ""),
        "filename": doc.get("filename", ""),
        "title": doc.get("title") or doc.get("filename", ""),
        "s3_key": doc.get("s3_key", ""),
        "file_type": doc.get("file_type", ""),
        "file_size": int(doc.get("file_size", 0)),
        "uploaded_at": doc.get("uploaded_at", ""),
        "status": doc.get("status", ""),
        "domain": doc.get("domain", "clinical_sops"),
        "department": doc.get("department", "General Operations"),
        "version": doc.get("version", "v1.0"),
        "lifecycle": doc.get("lifecycle", "approved"),
        "reference_id": doc.get("reference_id", ""),
        "review_date": doc.get("review_date", ""),
        "access_scope": doc.get("access_scope", "internal_staff"),
        "page_count": len(raw_pages) if raw_pages else 1,
    }
    if doc.get("error_message"):
        payload["error_message"] = doc["error_message"]
    if include_text:
        payload["extracted_text"] = doc.get("extracted_text", "")
        payload["pages"] = [
            {"page": int(p.get("page", 1)), "text": p.get("text", "")}
            for p in raw_pages
        ]
    return payload


def create_app() -> Flask:
    """Application factory for Flask & Gunicorn."""
    app = Flask(__name__)
    app.config.from_object(Config)

    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        max_mb = Config.MAX_FILE_SIZE_BYTES // (1024 * 1024)
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"File exceeds the maximum allowed size of {max_mb} MB.",
                }
            ),
            413,
        )

    @app.errorhandler(500)
    def handle_internal_error(_err):
        return (
            jsonify({"success": False, "error": "An unexpected server error occurred."}),
            500,
        )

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

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/documents")
    def documents_page():
        return redirect("/#/documents", code=302)

    @app.get("/documents/<document_id>")
    def document_details_page(document_id: str):
        return redirect("/#/documents", code=302)

    @app.get("/health")
    def health():
        if request.args.get("deep") == "1":
            try:
                get_document("__healthcheck__")
                return jsonify({"status": "ok", "dynamodb": "connected"}), 200
            except DynamoDBServiceError:
                return jsonify({"status": "degraded", "dynamodb": "unreachable"}), 503
        return jsonify({"status": "ok"}), 200

    # ─── Authentication Endpoints ─────────────────────────────────────────
    @app.post("/api/auth/login")
    def api_login():
        client_key = request.remote_addr or "unknown"
        if is_login_rate_limited(client_key):
            return (
                jsonify({"error": "Too many failed login attempts. Please wait a minute and try again."}),
                429,
            )

        data = request.get_json(silent=True) or {}
        username = data.get("username", "")
        password = data.get("password", "")
        user = authenticate_user(username, password)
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
                    "domains": HEALTHCARE_DOMAINS,
                    "access_scopes": ACCESS_SCOPES,
                    "lifecycles": sorted(LIFECYCLE_STATUSES),
                    "roles": sorted(ROLE_PERMISSIONS.keys()),
                }
            ),
            200,
        )

    # ─── Document Upload & Management ─────────────────────────────────────
    @app.post("/api/upload")
    def api_upload():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        if role not in {"admin", "clinician"}:
            log_audit_event(
                "ACCESS_DENIED",
                role,
                details="Upload blocked: requires admin or clinician role",
            )
            return (
                jsonify(
                    {"success": False, "error": "Only Admin or Clinician roles can upload documents."}
                ),
                403,
            )

        if "file" not in request.files:
            return jsonify({"success": False, "error": "No file part in request."}), 400

        uploaded_file = request.files["file"]
        file_bytes = uploaded_file.read()

        try:
            sanitized_name, file_type, file_size = validate_upload_file(
                uploaded_file.filename or "", file_bytes
            )
            meta = validate_healthcare_metadata(request.form, sanitized_name)
        except ValidationError as exc:
            return jsonify({"success": False, "error": exc.message}), exc.status_code

        document_id = str(uuid.uuid4())
        uploaded_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        s3_key = build_s3_key(document_id, sanitized_name)
        content_type = (
            "application/pdf" if file_type == "pdf" else "text/plain; charset=utf-8"
        )

        initial_record = {
            "document_id": document_id,
            "filename": sanitized_name,
            "s3_key": s3_key,
            "file_type": file_type,
            "file_size": file_size,
            "uploaded_at": uploaded_at,
            "status": "PROCESSING",
            "uploaded_by": user["username"],
            "uploaded_by_role": role,
            **meta,
        }

        record_created = False
        s3_uploaded = False

        try:
            create_document(initial_record)
            record_created = True

            upload_document(file_bytes, s3_key, content_type=content_type)
            s3_uploaded = True

            extracted = extract_text_and_pages(file_bytes, file_type)
            raw_text = str(extracted["text"])
            pages = extracted["pages"]

            cleaned = clean_text(raw_text)
            searchable = normalize_text(raw_text)

            validate_extracted_text_size(cleaned, searchable)
            completed_item = {
                **initial_record,
                "extracted_text": cleaned,
                "searchable_text": searchable,
                "pages": pages,
                "status": "COMPLETED",
            }
            validate_dynamodb_item_size(completed_item)

            update_document(
                document_id,
                {
                    "extracted_text": cleaned,
                    "searchable_text": searchable,
                    "pages": pages,
                    "status": "COMPLETED",
                },
            )

            log_audit_event(
                "UPLOAD",
                role,
                target_id=document_id,
                target_name=sanitized_name,
                details=f"user={user['username']}, domain={meta['domain']}, scope={meta['access_scope']}",
            )

            return (
                jsonify(
                    {
                        "success": True,
                        "message": "Document uploaded successfully",
                        "document_id": document_id,
                        "filename": sanitized_name,
                        "status": "COMPLETED",
                        "domain": meta["domain"],
                        "page_count": len(pages),
                    }
                ),
                201,
            )

        except (TextExtractionError, ValidationError) as exc:
            err_msg = getattr(exc, "message", str(exc))
            status_code = getattr(exc, "status_code", 422)
            _mark_failed_and_cleanup(
                document_id, s3_key, err_msg, record_created, s3_uploaded
            )
            return (
                jsonify(
                    {
                        "success": False,
                        "error": err_msg,
                        "document_id": document_id,
                        "status": "FAILED",
                    }
                ),
                status_code,
            )

        except (S3ServiceError, DynamoDBServiceError) as exc:
            logger.exception("AWS service failure during upload")
            err_msg = "Temporary AWS storage or database error. Please try again."
            _mark_failed_and_cleanup(
                document_id, s3_key, str(exc), record_created, s3_uploaded
            )
            return jsonify({"success": False, "error": err_msg}), 503

        except Exception:
            logger.exception("Unexpected failure during upload")
            _mark_failed_and_cleanup(
                document_id,
                s3_key,
                "Unexpected processing error",
                record_created,
                s3_uploaded,
            )
            return jsonify({"success": False, "error": "Failed to process document."}), 500

    @app.get("/api/documents")
    def api_list_documents():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        try:
            docs = list_documents(include_text=False)
            authorized = [
                doc
                for doc in docs
                if is_authorized(role, doc.get("access_scope", "internal_staff"))
            ]
            serialized = [_serialize_document(doc) for doc in authorized]
            total = len(serialized)
            completed = sum(1 for d in serialized if d["status"] == "COMPLETED")
            failed = sum(1 for d in serialized if d["status"] == "FAILED")
            return (
                jsonify(
                    {
                        "role": role,
                        "total": total,
                        "completed": completed,
                        "failed": failed,
                        "documents": serialized,
                    }
                ),
                200,
            )
        except DynamoDBServiceError:
            logger.exception("Failed to list documents from DynamoDB")
            return (
                jsonify({"error": "Unable to retrieve documents from database."}),
                503,
            )

    @app.get("/api/documents/<document_id>")
    def api_get_document(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            if not is_authorized(role, doc.get("access_scope", "internal_staff")):
                log_audit_event(
                    "ACCESS_DENIED",
                    role,
                    target_id=document_id,
                    target_name=doc.get("filename", ""),
                    details=f"user={user['username']} blocked from preview",
                )
                return (
                    jsonify({"error": "You are not authorized to view this document."}),
                    403,
                )
            log_audit_event(
                "PREVIEW",
                role,
                target_id=document_id,
                target_name=doc.get("filename", ""),
                details=f"user={user['username']}",
            )
            return jsonify(_serialize_document(doc, include_text=True)), 200
        except DynamoDBServiceError:
            logger.exception("Failed to retrieve document %s", document_id)
            return jsonify({"error": "Unable to retrieve document details."}), 503

    @app.get("/api/search")
    def api_search():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        query = request.args.get("q", "")
        file_type = request.args.get("type", "")
        domain = request.args.get("domain", "")
        department = request.args.get("department", "")
        lifecycle = request.args.get("lifecycle", "")
        reference_id = request.args.get("reference_id", "")
        try:
            results = search_documents(
                query,
                file_type=file_type,
                domain=domain,
                department=department,
                lifecycle=lifecycle,
                reference_id=reference_id,
                role=role,
            )
            log_audit_event(
                "SEARCH",
                role,
                target_name=query.strip(),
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

        role = user["role"]
        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            if not is_authorized(role, doc.get("access_scope", "internal_staff")):
                log_audit_event(
                    "ACCESS_DENIED",
                    role,
                    target_id=document_id,
                    target_name=doc.get("filename", ""),
                    details=f"user={user['username']} blocked from download",
                )
                return (
                    jsonify(
                        {"error": "You are not authorized to download this document."}
                    ),
                    403,
                )

            s3_key = doc.get("s3_key")
            if not s3_key:
                return jsonify({"error": "Original file reference is missing."}), 404

            url = generate_download_url(s3_key, filename=doc.get("filename", ""))
            log_audit_event(
                "DOWNLOAD",
                role,
                target_id=document_id,
                target_name=doc.get("filename", ""),
                details=f"user={user['username']}",
            )
            if request.args.get("format") == "json":
                return jsonify({"download_url": url}), 200
            return redirect(url, code=302)
        except (DynamoDBServiceError, S3ServiceError):
            logger.exception("Failed to generate download URL for %s", document_id)
            return jsonify({"error": "Unable to generate download link."}), 503

    @app.delete("/api/documents/<document_id>")
    def api_delete_document(document_id: str):
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        if role != "admin":
            log_audit_event(
                "ACCESS_DENIED",
                role,
                target_id=document_id,
                details=f"user={user['username']} blocked from delete (admin only)",
            )
            return (
                jsonify({"error": "Only Administrators can delete documents."}),
                403,
            )

        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            s3_key = doc.get("s3_key")
            delete_document_record(document_id)
            if s3_key:
                try:
                    delete_document(s3_key)
                except S3ServiceError:
                    logger.warning(
                        "Failed to delete S3 object %s during document removal", s3_key
                    )
            log_audit_event(
                "DELETE",
                role,
                target_id=document_id,
                target_name=doc.get("filename", ""),
                details=f"user={user['username']}",
            )
            return jsonify({"success": True, "document_id": document_id}), 200
        except DynamoDBServiceError as exc:
            msg = str(exc)
            status = 403 if "Permission denied" in msg else 503
            return (
                jsonify(
                    {"error": msg if status == 403 else "Unable to delete document."}
                ),
                status,
            )

    @app.get("/api/audit")
    def api_audit_logs():
        user, err_resp = _require_auth()
        if err_resp:
            return err_resp

        role = user["role"]
        if role != "admin":
            return (
                jsonify(
                    {"error": "Audit log is restricted to Administrators."}
                ),
                403,
            )
        try:
            events = list_audit_logs(limit=60)
            return jsonify({"events": events}), 200
        except DynamoDBServiceError:
            logger.exception("Failed to list audit logs")
            return jsonify({"error": "Unable to load audit logs."}), 503

    return app


def _mark_failed_and_cleanup(
    document_id: str,
    s3_key: str,
    error_message: str,
    record_created: bool,
    s3_uploaded: bool,
) -> None:
    """Best-effort failure status update in DynamoDB and S3 partial cleanup."""
    if s3_uploaded:
        try:
            delete_document(s3_key)
        except S3ServiceError:
            logger.warning("Failed to clean up S3 object %s after error", s3_key)

    if record_created:
        try:
            update_document(
                document_id,
                {
                    "status": "FAILED",
                    "error_message": error_message[:500],
                },
            )
        except DynamoDBServiceError:
            logger.warning("Failed to mark document %s as FAILED", document_id)


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=Config.DEBUG)
