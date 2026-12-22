"""Case-insensitive AND keyword search, domain filtering, and PDF page citations."""

from typing import Any, Dict, List, Tuple

from services.dynamodb_service import list_documents
from utils.validators import ValidationError, is_authorized


def parse_keywords(query: str) -> List[str]:
    """Validate and split a search query into lowercase keyword tokens."""
    cleaned = (query or "").strip().lower()
    if not cleaned:
        raise ValidationError("Search query cannot be empty.", 400)
    return [token for token in cleaned.split() if token]


def match_keywords(text: str, keywords: List[str]) -> bool:
    """Return True if every keyword appears in text (case-insensitive AND)."""
    if not keywords:
        return False
    lowered = (text or "").lower()
    return all(keyword.lower() in lowered for keyword in keywords)


def find_matched_pages(
    pages: List[Dict[str, Any]], keywords: List[str]
) -> Tuple[List[int], str]:
    """Identify which PDF pages contain query keywords and return best page text."""
    if not pages or not keywords:
        return [], ""

    all_match_pages: List[int] = []
    any_match_pages: List[int] = []
    best_text = ""

    for entry in pages:
        page_num = int(entry.get("page", 0))
        page_text = str(entry.get("text", ""))
        lowered = page_text.lower()
        if all(k.lower() in lowered for k in keywords):
            all_match_pages.append(page_num)
            if not best_text:
                best_text = page_text
        elif any(k.lower() in lowered for k in keywords):
            any_match_pages.append(page_num)
            if not best_text:
                best_text = page_text

    matched = all_match_pages if all_match_pages else any_match_pages
    return sorted(set(p for p in matched if p > 0)), best_text


def generate_snippet(text: str, keywords: List[str], window: int = 180) -> str:
    """Extract a concise preview snippet centered around the first keyword match."""
    if not text:
        return ""
    if len(text) <= window:
        return text

    lowered = text.lower()
    first_pos = -1
    for keyword in keywords:
        pos = lowered.find(keyword.lower())
        if pos != -1 and (first_pos == -1 or pos < first_pos):
            first_pos = pos

    if first_pos == -1:
        return text[:window].rstrip() + "..."

    half = window // 2
    start = max(0, first_pos - half)
    end = min(len(text), start + window)
    if end - start < window:
        start = max(0, end - window)

    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


def _matches_filters(
    doc: Dict[str, Any],
    file_type: str = "",
    domain: str = "",
    department: str = "",
    lifecycle: str = "",
    reference_id: str = "",
) -> bool:
    """Check whether a document satisfies all optional healthcare metadata filters."""
    if file_type in {"pdf", "txt"} and doc.get("file_type", "").lower() != file_type:
        return False
    if domain and domain != "all" and doc.get("domain", "clinical_sops").lower() != domain:
        return False
    if department and department != "all":
        if doc.get("department", "").lower() != department:
            return False
    if lifecycle and lifecycle != "all":
        if doc.get("lifecycle", "approved").lower() != lifecycle:
            return False
    if reference_id:
        doc_ref = doc.get("reference_id", "").lower()
        if reference_id not in doc_ref:
            return False
    return True


def search_documents(
    query: str,
    file_type: str = "",
    domain: str = "",
    department: str = "",
    lifecycle: str = "",
    reference_id: str = "",
    role: str = "admin",
) -> Dict[str, Any]:
    """Search authorized COMPLETED documents for all query keywords and filters."""
    keywords = parse_keywords(query)
    completed_docs = list_documents(status_filter="COMPLETED")

    norm_type = (file_type or "").strip().lower()
    norm_domain = (domain or "").strip().lower()
    norm_dept = (department or "").strip().lower()
    norm_life = (lifecycle or "").strip().lower()
    norm_ref = (reference_id or "").strip().lower()

    matches: List[Dict[str, Any]] = []
    for doc in completed_docs:
        if not is_authorized(role, doc.get("access_scope", "internal_staff")):
            continue
        if not _matches_filters(doc, norm_type, norm_domain, norm_dept, norm_life, norm_ref):
            continue

        # Allow matching across extracted text + key metadata (title, reference_id, department)
        combined_searchable = " ".join(
            [
                doc.get("searchable_text", ""),
                doc.get("title", "").lower(),
                doc.get("reference_id", "").lower(),
                doc.get("department", "").lower(),
                doc.get("filename", "").lower(),
            ]
        )
        if not match_keywords(combined_searchable, keywords):
            continue

        matched_pages, best_page_text = find_matched_pages(doc.get("pages", []), keywords)
        preview_source = best_page_text or doc.get("extracted_text", "")
        matches.append(
            {
                "document_id": doc["document_id"],
                "filename": doc.get("filename", ""),
                "title": doc.get("title") or doc.get("filename", ""),
                "file_type": doc.get("file_type", ""),
                "file_size": int(doc.get("file_size", 0)),
                "uploaded_at": doc.get("uploaded_at", ""),
                "domain": doc.get("domain", "clinical_sops"),
                "department": doc.get("department", "General Operations"),
                "version": doc.get("version", "v1.0"),
                "lifecycle": doc.get("lifecycle", "approved"),
                "reference_id": doc.get("reference_id", ""),
                "access_scope": doc.get("access_scope", "internal_staff"),
                "matched_pages": matched_pages,
                "snippet": generate_snippet(preview_source, keywords),
            }
        )

    result: Dict[str, Any] = {
        "query": query.strip(),
        "total_results": len(matches),
        "documents": matches,
    }
    if not matches:
        result["message"] = "No matching documents found."
    return result
