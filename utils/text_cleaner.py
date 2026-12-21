"""Text cleaning and normalization utilities."""

import re
import unicodedata


def clean_text(text: str) -> str:
    """Normalize Unicode and collapse repeated whitespace/line breaks."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", text)
    # Collapse all whitespace sequences (spaces, tabs, newlines) into single spaces
    cleaned = re.sub(r"\s+", " ", normalized).strip()
    return cleaned


def normalize_text(text: str) -> str:
    """Return a lowercase, cleaned string for case-insensitive keyword search."""
    return clean_text(text).lower()
