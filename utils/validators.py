"""Input, file, size, and healthcare metadata validation helpers."""

import json
import os
import re
from typing import Any, Dict, Tuple

from config import Config

HEALTHCARE_DOMAINS: Dict[str, str] = {
    "patient_records": "Patient & Diagnostic Records (Synthetic)",
    "clinical_sops": "Hospital Policies & Clinical SOPs",
    "biomedical_facilities": "Biomedical Equipment & Facilities",
    "billing_claims": "Billing, Insurance & Procurement",
    "compliance_quality": "Compliance, Accreditation & Quality",
    "research_education": "Medical Research & Patient Education",
}

LIFECYCLE_STATUSES = {"approved", "under_review", "draft", "archived"}

ACCESS_SCOPES = {
    "public": "Public / General Staff",
    "internal_staff": "Internal Hospital Staff",
    "clinical_restricted": "Authorized Clinical & Records Staff",
    "biomedical_ops": "Biomedical & Facilities Team",
    "finance_claims": "Billing & Claims Case Workers",
    "quality_compliance": "Quality & Accreditation Auditors",
}

ROLE_PERMISSIONS: Dict[str, set] = {
    "admin": set(ACCESS_SCOPES.keys()),
    "clinician": {"public", "internal_staff", "clinical_restricted"},
    "records_staff": {"public", "internal_staff", "clinical_restricted"},
    "biomedical": {"public", "internal_staff", "biomedical_ops"},
    "billing": {"public", "internal_staff", "finance_claims"},
    "compliance": {"public", "internal_staff", "quality_compliance"},
    "public": {"public"},
}


class ValidationError(Exception):
    """Raised when an uploaded file, metadata, or query fails validation."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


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
        raise ValidationError(
            f"Unsupported file type '.{ext}'. Only PDF and TXT files are allowed.", 415
        )

    file_size = len(file_bytes)
    if file_size == 0:
        raise ValidationError("Uploaded file is empty.", 400)

    if file_size > Config.MAX_FILE_SIZE_BYTES:
        max_mb = Config.MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise ValidationError(
            f"File exceeds the maximum allowed size of {max_mb} MB.", 413
        )

    if ext == "pdf" and not file_bytes.lstrip().startswith(b"%PDF-"):
        raise ValidationError("Invalid PDF file signature.", 415)

    return sanitized, ext, file_size


def validate_healthcare_metadata(
    form_data: Dict[str, Any], fallback_filename: str
) -> Dict[str, str]:
    """Validate and normalize domain-specific healthcare metadata."""
    domain = (form_data.get("domain") or "clinical_sops").strip().lower()
    if domain not in HEALTHCARE_DOMAINS:
        raise ValidationError(
            f"Unsupported healthcare domain '{domain}'.", 400
        )

    title = (form_data.get("title") or "").strip() or fallback_filename
    department = (form_data.get("department") or "General Operations").strip()
    version = (form_data.get("version") or "v1.0").strip()
    lifecycle = (form_data.get("lifecycle") or "approved").strip().lower()
    if lifecycle not in LIFECYCLE_STATUSES:
        raise ValidationError(
            f"Invalid lifecycle status '{lifecycle}'.", 400
        )

    default_scope = (
        "clinical_restricted" if domain == "patient_records" else "internal_staff"
    )
    access_scope = (form_data.get("access_scope") or default_scope).strip().lower()
    if access_scope not in ACCESS_SCOPES:
        raise ValidationError(f"Invalid access scope '{access_scope}'.", 400)

    reference_id = (form_data.get("reference_id") or "").strip()
    if domain == "patient_records" and not reference_id:
        raise ValidationError(
            "Synthetic Patient/Encounter ID (e.g. DEMO-P001) is required for Patient & Diagnostic Records.",
            400,
        )

    review_date = (form_data.get("review_date") or "").strip()

    return {
        "domain": domain,
        "title": title[:140],
        "department": department[:80],
        "version": version[:32],
        "lifecycle": lifecycle,
        "access_scope": access_scope,
        "reference_id": reference_id[:64],
        "review_date": review_date[:32],
    }


def is_authorized(role: str, access_scope: str) -> bool:
    """Check whether the active user role may access a document's scope."""
    normalized_role = (role or "admin").strip().lower()
    allowed_scopes = ROLE_PERMISSIONS.get(normalized_role, ROLE_PERMISSIONS["public"])
    scope = (access_scope or "internal_staff").strip().lower()
    return scope in allowed_scopes


def validate_extracted_text_size(extracted_text: str, searchable_text: str) -> None:
    """Ensure extracted and searchable text stay within 128 KiB each."""
    limit = Config.MAX_EXTRACTED_TEXT_BYTES
    if len(extracted_text.encode("utf-8")) > limit:
        raise ValidationError(
            "Extracted text exceeds the 128 KiB limit and cannot be indexed.", 422
        )
    if len(searchable_text.encode("utf-8")) > limit:
        raise ValidationError(
            "Searchable text exceeds the 128 KiB limit and cannot be indexed.", 422
        )


def validate_dynamodb_item_size(item: dict) -> None:
    """Ensure serialized DynamoDB item stays below the 400 KB limit."""
    approx_bytes = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
    if approx_bytes >= Config.MAX_DYNAMODB_ITEM_BYTES:
        raise ValidationError(
            "Document record exceeds DynamoDB's 400 KB item size limit.", 422
        )
