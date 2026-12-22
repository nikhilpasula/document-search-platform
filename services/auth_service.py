"""Application-level authentication, rate limiting, and demo user store."""

import os
import time
from typing import Dict, List, Optional

from werkzeug.security import check_password_hash, generate_password_hash

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW_SECONDS = 60
_FAILED_ATTEMPTS: Dict[str, List[float]] = {}


def _build_demo_users() -> Dict[str, Dict[str, str]]:
    """Create demo user accounts from environment variables or safe prototype defaults."""
    admin_pw = os.getenv("ADMIN_PASSWORD", "Admin@123")
    clinician_pw = os.getenv("CLINICIAN_PASSWORD", "Clinic@123")
    user_pw = os.getenv("USER_PASSWORD", "User@123")

    return {
        "admin": {
            "username": "admin",
            "display_name": "Admin Officer",
            "role": "admin",
            "password_hash": generate_password_hash(admin_pw),
        },
        "clinician": {
            "username": "clinician",
            "display_name": "Dr. Sarah (Clinician)",
            "role": "clinician",
            "password_hash": generate_password_hash(clinician_pw),
        },
        "user": {
            "username": "user",
            "display_name": "Staff Member",
            "role": "user",
            "password_hash": generate_password_hash(user_pw),
        },
    }


DEMO_USERS = _build_demo_users()


def is_login_rate_limited(client_key: str) -> bool:
    """Return True if the client key exceeded MAX_FAILED_ATTEMPTS in the window."""
    now = time.monotonic()
    recent = [
        ts for ts in _FAILED_ATTEMPTS.get(client_key, [])
        if now - ts < LOCKOUT_WINDOW_SECONDS
    ]
    _FAILED_ATTEMPTS[client_key] = recent
    return len(recent) >= MAX_FAILED_ATTEMPTS


def record_failed_login(client_key: str) -> None:
    """Record a failed login timestamp for rate limiting."""
    now = time.monotonic()
    recent = [
        ts for ts in _FAILED_ATTEMPTS.get(client_key, [])
        if now - ts < LOCKOUT_WINDOW_SECONDS
    ]
    recent.append(now)
    _FAILED_ATTEMPTS[client_key] = recent


def clear_login_attempts(client_key: str) -> None:
    """Reset failed login counter on successful authentication."""
    _FAILED_ATTEMPTS.pop(client_key, None)


def authenticate_user(username: str, password: str) -> Optional[Dict[str, str]]:
    """Verify username and password, returning safe user info or None."""
    key = (username or "").strip().lower()
    record = DEMO_USERS.get(key)
    if not record or not password:
        return None
    if not check_password_hash(record["password_hash"], password):
        return None
    return {
        "username": record["username"],
        "display_name": record["display_name"],
        "role": record["role"],
    }
