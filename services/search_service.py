"""CampusSearch academic keyword search, deterministic ranking, and page excerpts."""

from typing import Any, Dict, List, Optional
import unicodedata

from services.dynamodb_service import list_documents
from utils.validators import ValidationError, can_view_document


def normalize_for_match(text: str) -> str:
    """NFKC + casefold normalization for matching without storing duplicate text."""
    return unicodedata.normalize("NFKC", text or "").casefold()


def parse_keywords(query: str) -> List[str]:
    """Validate query (1-150 chars, max 12 distinct terms) and split on whitespace."""
    trimmed = (query or "").strip()
    if not trimmed:
        raise ValidationError("Search query cannot be empty.", 400, "INVALID_QUERY")
    if len(trimmed) > 150:
        raise ValidationError("Search query must be 150 characters or fewer.", 400, "INVALID_QUERY")

    seen = []
    for raw_tok in normalize_for_match(trimmed).split():
        if raw_tok and raw_tok not in seen:
            seen.append(raw_tok)
    if not seen:
        raise ValidationError("Search query cannot be empty.", 400, "INVALID_QUERY")
    if len(seen) > 12:
        raise ValidationError("Search query supports at most 12 distinct terms.", 400, "INVALID_QUERY")
    return seen


def match_keywords(text: str, keywords: List[str]) -> bool:
    """Return True if every keyword appears in text (case-insensitive AND)."""
    if not keywords:
        return False
    lowered = normalize_for_match(text)
    return all(normalize_for_match(k) in lowered for k in keywords)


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


def _build_excerpts_and_score(
    doc: Dict[str, Any], keywords: List[str]
) -> Optional[Dict[str, Any]]:
    """Compute deterministic CampusSearch score, match_type, and up to 3 excerpts."""
    title = str(doc.get("title") or doc.get("filename") or "")
    tags = [str(t) for t in (doc.get("tags") or [])]
    pages = doc.get("pages") or []

    title_norm = normalize_for_match(title)
    meta_norm = normalize_for_match(" ".join([title, *tags]))

    page_norms = [normalize_for_match(str(p.get("text", ""))) for p in pages]
    combined_norm = " ".join([meta_norm, *page_norms])

    if not all(term in combined_norm for term in keywords):
        return None

    all_pages_norm = " ".join(page_norms)
    distinct_terms_in_pages = sum(1 for term in keywords if term in all_pages_norm)

    single_page_full_hits = []
    partial_page_hits = []
    for entry, p_norm in zip(pages, page_norms):
        page_no = entry.get("page_no")
        page_no_int = int(page_no) if page_no is not None else None
        raw_text = str(entry.get("text", ""))
        if all(term in p_norm for term in keywords):
            single_page_full_hits.append((page_no_int, raw_text))
        elif any(term in p_norm for term in keywords):
            partial_page_hits.append((page_no_int, raw_text))

    excerpts: List[Dict[str, Any]] = []
    for page_no_int, raw_text in (single_page_full_hits + partial_page_hits)[:3]:
        excerpts.append(
            {
                "page_no": page_no_int,
                "text": generate_snippet(raw_text, keywords, window=200),
            }
        )

    if excerpts:
        match_type = "content"
        cross_page = len(single_page_full_hits) == 0 and len(keywords) > 1
    else:
        match_type = "metadata_only"
        cross_page = False

    score = (
        (5 if all(term in title_norm for term in keywords) else 0)
        + (3 if single_page_full_hits else 0)
        + min(3, distinct_terms_in_pages)
    )

    return {
        "score": score,
        "match_type": match_type,
        "cross_page": cross_page,
        "excerpts": excerpts,
    }


def _exact_filters_match(doc: Dict[str, Any], filters: Dict[str, Any]) -> bool:
    if filters.get("file_type") and filters["file_type"] != "all":
        if doc.get("file_type", "").lower() != filters["file_type"]:
            return False
    if filters.get("branch") and filters["branch"] != "ALL":
        if doc.get("branch", "").upper() != filters["branch"]:
            return False
    if filters.get("semester") not in (None, "", "ALL"):
        try:
            if int(doc.get("semester", -1)) != int(filters["semester"]):
                return False
        except (TypeError, ValueError):
            return False
    if filters.get("subject_code") and filters["subject_code"] != "ALL":
        if doc.get("subject_code", "").upper() != filters["subject_code"]:
            return False
    if filters.get("document_category") and filters["document_category"] != "ALL":
        if doc.get("document_category", "").upper() != filters["document_category"]:
            return False
    if filters.get("academic_year") and filters["academic_year"] != "ALL":
        if doc.get("academic_year", "") != filters["academic_year"]:
            return False
    if filters.get("unit") not in (None, "", "ALL"):
        try:
            if doc.get("unit") is None or int(doc["unit"]) != int(filters["unit"]):
                return False
        except (TypeError, ValueError):
            return False
    return True


def search_documents(
    query: str,
    filters: Optional[Dict[str, Any]] = None,
    user: Optional[Dict[str, str]] = None,
    page: int = 1,
    page_size: int = 20,
    include_unpublished: bool = False,
) -> Dict[str, Any]:
    """Search authorized CampusSearch documents with deterministic ranking and pagination."""
    keywords = parse_keywords(query)
    raw_filters = filters or {}
    norm_filters = {
        "file_type": str(raw_filters.get("file_type") or "").strip().lower(),
        "branch": str(raw_filters.get("branch") or "").strip().upper(),
        "semester": raw_filters.get("semester"),
        "subject_code": str(raw_filters.get("subject_code") or "").strip().upper(),
        "document_category": str(raw_filters.get("document_category") or "").strip().upper(),
        "academic_year": str(raw_filters.get("academic_year") or "").strip(),
        "unit": raw_filters.get("unit"),
    }

    all_docs = list_documents(include_pages=True)
    matches: List[Dict[str, Any]] = []

    for doc in all_docs:
        ext_status = doc.get("extraction_status", "COMPLETED")
        pub_status = doc.get("publication_status", "PUBLISHED")
        if include_unpublished:
            if not can_view_document(user, doc):
                continue
        else:
            is_own_private = (
                user is not None
                and pub_status == "PRIVATE"
                and doc.get("uploaded_by") == user.get("username")
            )
            if ext_status != "COMPLETED" or (pub_status != "PUBLISHED" and not is_own_private):
                continue
            if user and not can_view_document(user, doc):
                continue

        if not _exact_filters_match(doc, norm_filters):
            continue

        scored = _build_excerpts_and_score(doc, keywords)
        if not scored:
            continue

        matches.append(
            {
                "document_id": doc["document_id"],
                "title": doc.get("title") or doc.get("filename", ""),
                "filename": doc.get("filename", ""),
                "file_type": doc.get("file_type", ""),
                "file_size": int(doc.get("file_size", 0)),
                "branch": doc.get("branch", "CSE"),
                "semester": int(doc.get("semester", 5)),
                "subject_code": doc.get("subject_code", "CN"),
                "subject_name": doc.get("subject_name", "Computer Networks"),
                "document_category": doc.get("document_category", "LECTURE_NOTES"),
                "academic_year": doc.get("academic_year", "2025-2026"),
                "unit": int(doc["unit"]) if doc.get("unit") is not None else None,
                "tags": doc.get("tags") or [],
                "page_count": int(doc.get("page_count", 0)),
                "uploaded_at": doc.get("uploaded_at", ""),
                "publication_status": pub_status,
                "score": scored["score"],
                "match_type": scored["match_type"],
                "cross_page": scored["cross_page"],
                "excerpts": scored["excerpts"],
            }
        )

    matches.sort(key=lambda d: d["document_id"])
    matches.sort(key=lambda d: d["uploaded_at"], reverse=True)
    matches.sort(key=lambda d: d["score"], reverse=True)

    total = len(matches)
    page_num = max(1, int(page or 1))
    start = (page_num - 1) * page_size
    paginated = matches[start : start + page_size]

    result: Dict[str, Any] = {
        "query": query.strip(),
        "page": page_num,
        "page_size": page_size,
        "total_results": total,
        "documents": paginated,
    }
    if not paginated:
        result["message"] = "No matching documents found."
    return result
