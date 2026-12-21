"""Flask application entrypoint for DocSearch."""

from datetime import datetime, timezone
import logging
import uuid

from flask import Flask, jsonify, redirect, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

from config import Config
from services.dynamodb_service import (
    DynamoDBServiceError,
    create_document,
    delete_document_record,
    get_document,
    list_documents,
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
from services.text_extractor import TextExtractionError, extract_text
from utils.text_cleaner import clean_text, normalize_text
from utils.validators import (
    ValidationError,
    validate_dynamodb_item_size,
    validate_extracted_text_size,
    validate_upload_file,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _serialize_document(doc: dict, include_text: bool = False) -> dict:
    """Convert a DynamoDB item into a JSON-safe dictionary."""
    payload = {
        "document_id": doc.get("document_id", ""),
        "filename": doc.get("filename", ""),
        "s3_key": doc.get("s3_key", ""),
        "file_type": doc.get("file_type", ""),
        "file_size": int(doc.get("file_size", 0)),
        "uploaded_at": doc.get("uploaded_at", ""),
        "status": doc.get("status", ""),
    }
    if doc.get("error_message"):
        payload["error_message"] = doc["error_message"]
    if include_text:
        payload["extracted_text"] = doc.get("extracted_text", "")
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

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/documents")
    def documents_page():
        return render_template("documents.html")

    @app.get("/documents/<document_id>")
    def document_details_page(document_id: str):
        return render_template("document_details.html", document_id=document_id)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"}), 200

    @app.post("/api/upload")
    def api_upload():
        if "file" not in request.files:
            return jsonify({"success": False, "error": "No file part in request."}), 400

        uploaded_file = request.files["file"]
        file_bytes = uploaded_file.read()

        try:
            sanitized_name, file_type, file_size = validate_upload_file(
                uploaded_file.filename or "", file_bytes
            )
        except ValidationError as exc:
            return jsonify({"success": False, "error": exc.message}), exc.status_code

        document_id = str(uuid.uuid4())
        uploaded_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        s3_key = build_s3_key(document_id, sanitized_name)
        content_type = "application/pdf" if file_type == "pdf" else "text/plain; charset=utf-8"

        initial_record = {
            "document_id": document_id,
            "filename": sanitized_name,
            "s3_key": s3_key,
            "file_type": file_type,
            "file_size": file_size,
            "uploaded_at": uploaded_at,
            "status": "PROCESSING",
        }

        record_created = False
        s3_uploaded = False

        try:
            create_document(initial_record)
            record_created = True

            upload_document(file_bytes, s3_key, content_type=content_type)
            s3_uploaded = True

            raw_text = extract_text(file_bytes, file_type)
            cleaned = clean_text(raw_text)
            searchable = normalize_text(raw_text)

            validate_extracted_text_size(cleaned, searchable)
            completed_item = {
                **initial_record,
                "extracted_text": cleaned,
                "searchable_text": searchable,
                "status": "COMPLETED",
            }
            validate_dynamodb_item_size(completed_item)

            update_document(
                document_id,
                {
                    "extracted_text": cleaned,
                    "searchable_text": searchable,
                    "status": "COMPLETED",
                },
            )

            return (
                jsonify(
                    {
                        "success": True,
                        "message": "Document uploaded successfully",
                        "document_id": document_id,
                        "filename": sanitized_name,
                        "status": "COMPLETED",
                    }
                ),
                201,
            )

        except (TextExtractionError, ValidationError) as exc:
            err_msg = getattr(exc, "message", str(exc))
            status_code = getattr(exc, "status_code", 422)
            _mark_failed_and_cleanup(document_id, s3_key, err_msg, record_created, s3_uploaded)
            return jsonify({"success": False, "error": err_msg, "document_id": document_id, "status": "FAILED"}), status_code

        except (S3ServiceError, DynamoDBServiceError) as exc:
            logger.exception("AWS service failure during upload")
            err_msg = "Temporary AWS storage or database error. Please try again."
            _mark_failed_and_cleanup(document_id, s3_key, str(exc), record_created, s3_uploaded)
            return jsonify({"success": False, "error": err_msg}), 503

        except Exception as exc:
            logger.exception("Unexpected failure during upload")
            _mark_failed_and_cleanup(document_id, s3_key, "Unexpected processing error", record_created, s3_uploaded)
            return jsonify({"success": False, "error": "Failed to process document."}), 500

    @app.get("/api/documents")
    def api_list_documents():
        try:
            docs = list_documents()
            serialized = [_serialize_document(doc) for doc in docs]
            total = len(serialized)
            completed = sum(1 for d in serialized if d["status"] == "COMPLETED")
            failed = sum(1 for d in serialized if d["status"] == "FAILED")
            return (
                jsonify(
                    {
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
            return jsonify({"error": "Unable to retrieve documents from database."}), 503

    @app.get("/api/documents/<document_id>")
    def api_get_document(document_id: str):
        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404
            return jsonify(_serialize_document(doc, include_text=True)), 200
        except DynamoDBServiceError:
            logger.exception("Failed to retrieve document %s", document_id)
            return jsonify({"error": "Unable to retrieve document details."}), 503

    @app.get("/api/search")
    def api_search():
        query = request.args.get("q", "")
        file_type = request.args.get("type", "")
        try:
            results = search_documents(query, file_type=file_type)
            return jsonify(results), 200
        except ValidationError as exc:
            return jsonify({"error": exc.message}), exc.status_code
        except DynamoDBServiceError:
            logger.exception("Search failed due to DynamoDB error")
            return jsonify({"error": "Search service is temporarily unavailable."}), 503

    @app.delete("/api/documents/<document_id>")
    def api_delete_document(document_id: str):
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
                    logger.warning("Failed to delete S3 object %s during document removal", s3_key)
            return jsonify({"success": True, "document_id": document_id}), 200
        except DynamoDBServiceError as exc:
            msg = str(exc)
            status = 403 if "Permission denied" in msg else 503
            return jsonify({"error": msg if status == 403 else "Unable to delete document."}), status

    @app.get("/api/documents/<document_id>/download")
    def api_download_document(document_id: str):
        try:
            doc = get_document(document_id)
            if not doc:
                return jsonify({"error": "Document not found."}), 404

            s3_key = doc.get("s3_key")
            if not s3_key:
                return jsonify({"error": "Original file reference is missing."}), 404

            url = generate_download_url(s3_key, filename=doc.get("filename", ""))
            if request.args.get("format") == "json":
                return jsonify({"download_url": url}), 200
            return redirect(url, code=302)
        except (DynamoDBServiceError, S3ServiceError):
            logger.exception("Failed to generate download URL for %s", document_id)
            return jsonify({"error": "Unable to generate download link."}), 503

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
