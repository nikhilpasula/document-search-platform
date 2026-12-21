"""Case-insensitive AND keyword search and snippet generation."""

from typing import Any, Dict, List

from services.dynamodb_service import list_documents
from utils.validators import ValidationError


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


def generate_snippet(text: str, keywords: List[str], window: int = 160) -> str:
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


def search_documents(query: str, file_type: str = "") -> Dict[str, Any]:
    """Search COMPLETED documents in DynamoDB for all query keywords."""
    keywords = parse_keywords(query)
    completed_docs = list_documents(status_filter="COMPLETED")
    normalized_type = (file_type or "").strip().lower()

    matches: List[Dict[str, Any]] = []
    for doc in completed_docs:
        if normalized_type in {"pdf", "txt"} and doc.get("file_type", "").lower() != normalized_type:
            continue
        searchable = doc.get("searchable_text", "")
        if match_keywords(searchable, keywords):
            preview_source = doc.get("extracted_text", "")
            matches.append(
                {
                    "document_id": doc["document_id"],
                    "filename": doc.get("filename", ""),
                    "file_type": doc.get("file_type", ""),
                    "file_size": int(doc.get("file_size", 0)),
                    "uploaded_at": doc.get("uploaded_at", ""),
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
