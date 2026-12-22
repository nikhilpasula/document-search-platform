"""Input, file, size, academic taxonomy, and authorization validation helpers."""

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from config import Config

BRANCHES: Dict[str, str] = {
    "CSE": "Computer Science & Engineering",
    "ECE": "Electronics & Communication",
    "IT": "Information Technology",
    "AIML": "AI & Machine Learning",
    "GENERAL": "General / Institution-Wide",
}

SUBJECTS: Dict[str, str] = {
    "CN": "Computer Networks",
    "OS": "Operating Systems",
    "DBMS": "Database Management Systems",
    "DSA": "Data Structures & Algorithms",
    "CLOUD": "Cloud Computing",
    "GENERAL": "General Circulars",
}

DOCUMENT_CATEGORIES: Dict[str, str] = {
    "LECTURE_NOTES": "Lecture Notes",
    "QUESTION_PAPER": "Question Paper",
    "QUESTION_BANK": "Question Bank",
    "ASSIGNMENT": "Assignment",
    "REFERENCE": "Reference Material",
    "SYLLABUS": "Syllabus",
    "CIRCULAR": "Academic Circular",
}

EXTRACTION_STATUSES = {"PROCESSING", "COMPLETED", "FAILED"}
PUBLICATION_STATUSES = {"PRIVATE", "PENDING_REVIEW", "RETURNED", "PUBLISHED", "ARCHIVED"}
VALID_ROLES = {"STUDENT", "FACULTY", "ADMIN"}


class ValidationError(Exception):
    """Raised when an uploaded file, metadata, or query fails validation."""

    def __init__(self, message: str, status_code: int = 400, code: str = "VALIDATION_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def sanitize_filename(filename: str) -> str:
    """Strip directory paths and unsafe characters from a filename."""
    base = os.path.basename((filename or "").strip())
    sanitized = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    sanitized = re.sub(r"_+", "_", sanitized).strip("._")
    return sanitized


def validate_upload_file(filename: str, file_bytes: bytes) -> Tuple[str, str, int]:
    """Validate filename, extension, and size."""
    if not filename or not filename.strip():
        raise ValidationError("No file selected. Please choose a PDF or TXT file.", 400)

    sanitized = sanitize_filename(filename)
    if not sanitized or "." not in sanitized:
        raise ValidationError(
            "Invalid filename. File must have a .pdf or .txt extension.", 400
        )

    ext = sanitized.rsplit(".", 1)[1].lower()
    if ext not in Config.ALLOWED_EXTENSIONS:
        allowed_list = ", ".join(sorted(e.upper() for e in Config.ALLOWED_EXTENSIONS))
        raise ValidationError(
            f"Unsupported file type '.{ext}'. Allowed formats: {allowed_list}.", 415
        )

    file_size = len(file_bytes)
    if file_size == 0:
        raise ValidationError("Uploaded file is empty.", 400)

    if file_size > Config.MAX_FILE_SIZE_BYTES:
        max_mb = Config.MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise ValidationError(
            f"File exceeds the maximum allowed size of {max_mb} MiB.", 413
        )

    if ext == "pdf" and not file_bytes.lstrip().startswith(b"%PDF-"):
        raise ValidationError("Invalid PDF file signature.", 415)
    if ext in {"docx", "pptx"} and not file_bytes.startswith(b"PK"):
        raise ValidationError(f"Invalid {ext.upper()} archive signature.", 415)

    return sanitized, ext, file_size


def _parse_tags(raw_tags: Any) -> List[str]:
    if not raw_tags:
        return []
    if isinstance(raw_tags, list):
        items = [str(t).strip() for t in raw_tags]
    else:
        items = [t.strip() for t in str(raw_tags).split(",")]
    cleaned = [t[:40] for t in items if t]
    if len(cleaned) > 10:
        raise ValidationError("Maximum 10 tags are allowed per document.", 400, "INVALID_METADATA")
    return cleaned


def _validate_academic_year(year_str: str) -> str:
    match = re.fullmatch(r"(20\d{2})-(20\d{2})", year_str.strip())
    if not match:
        raise ValidationError(
            "Academic year must be in YYYY-YYYY format (e.g. 2025-2026).",
            400,
            "INVALID_METADATA",
        )
    start, end = int(match.group(1)), int(match.group(2))
    if end != start + 1:
        raise ValidationError(
            "Academic year must be consecutive years (e.g. 2025-2026).",
            400,
            "INVALID_METADATA",
        )
    return f"{start}-{end}"


def validate_academic_metadata(
    form_data: Dict[str, Any], fallback_filename: str = ""
) -> Dict[str, Any]:
    """Validate and normalize CampusSearch academic taxonomy metadata."""
    title = (form_data.get("title") or "").strip() or fallback_filename
    if not title:
        raise ValidationError("Document title is required.", 400, "INVALID_METADATA")
    if len(title) > 160:
        raise ValidationError("Document title must be 160 characters or fewer.", 400, "INVALID_METADATA")

    branch = (form_data.get("branch") or "CSE").strip().upper()
    if branch not in BRANCHES:
        raise ValidationError(f"Select a valid branch ({', '.join(BRANCHES)}).", 400, "INVALID_METADATA")

    category = (form_data.get("document_category") or "LECTURE_NOTES").strip().upper()
    if category not in DOCUMENT_CATEGORIES:
        raise ValidationError("Select a valid document category.", 400, "INVALID_METADATA")

    subject_code = (form_data.get("subject_code") or ("GENERAL" if category == "CIRCULAR" and branch == "GENERAL" else "CN")).strip().upper()
    if subject_code not in SUBJECTS:
        raise ValidationError("Select a valid subject.", 400, "INVALID_METADATA")
    subject_name = SUBJECTS[subject_code]

    raw_sem = form_data.get("semester")
    if category == "CIRCULAR" and branch == "GENERAL" and subject_code == "GENERAL":
        semester = 0 if raw_sem in (None, "", 0, "0") else int(raw_sem)
        if semester != 0:
            raise ValidationError("General institution circulars use semester 0.", 400, "INVALID_METADATA")
    else:
        try:
            semester = int(raw_sem if raw_sem not in (None, "") else 5)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Semester must be an integer between 1 and 8.", 400, "INVALID_METADATA") from exc
        if not 1 <= semester <= 8:
            raise ValidationError("Semester must be between 1 and 8 for academic materials.", 400, "INVALID_METADATA")

    academic_year = _validate_academic_year(form_data.get("academic_year") or "2025-2026")

    raw_unit = form_data.get("unit")
    unit: Optional[int] = None
    if raw_unit not in (None, ""):
        try:
            unit = int(raw_unit)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Unit must be an integer between 1 and 5.", 400, "INVALID_METADATA") from exc
        if not 1 <= unit <= 5:
            raise ValidationError("Unit must be between 1 and 5.", 400, "INVALID_METADATA")

    tags = _parse_tags(form_data.get("tags"))

    result: Dict[str, Any] = {
        "title": title,
        "branch": branch,
        "semester": semester,
        "subject_code": subject_code,
        "subject_name": subject_name,
        "document_category": category,
        "academic_year": academic_year,
        "tags": tags,
    }
    if unit is not None:
        result["unit"] = unit
    return result


def can_view_document(user: Optional[Dict[str, str]], doc: Dict[str, Any]) -> bool:
    """Enforce CampusSearch visibility rules per role and document lifecycle."""
    if not user or not doc:
        return False
    role = user.get("role", "").upper()
    username = user.get("username", "")
    ext_status = doc.get("extraction_status", "COMPLETED")
    pub_status = doc.get("publication_status", "PUBLISHED")

    if role == "ADMIN":
        return True
    if role == "STUDENT":
        if ext_status == "COMPLETED" and pub_status == "PUBLISHED":
            return True
        return pub_status == "PRIVATE" and doc.get("uploaded_by") == username
    if role == "FACULTY":
        if ext_status == "COMPLETED" and pub_status == "PUBLISHED":
            return True
        return pub_status != "PRIVATE" and doc.get("uploaded_by") == username
    return False


def validate_extracted_text_size(pages: List[Dict[str, Any]]) -> None:
    """Ensure total UTF-8 cleaned page text stays within 128 KiB."""
    total_bytes = sum(len(str(p.get("text", "")).encode("utf-8")) for p in pages)
    if total_bytes > Config.MAX_EXTRACTED_TEXT_BYTES:
        raise ValidationError(
            "Extracted text exceeds the 128 KiB limit and cannot be indexed.",
            422,
            "TEXT_TOO_LARGE",
        )


def validate_dynamodb_item_size(item: dict) -> None:
    """Ensure serialized DynamoDB item stays below the 400 KB limit."""
    approx_bytes = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
    if approx_bytes >= Config.MAX_DYNAMODB_ITEM_BYTES:
        raise ValidationError(
            "Document record exceeds DynamoDB's 400 KB item size limit.",
            422,
            "ITEM_TOO_LARGE",
        )
