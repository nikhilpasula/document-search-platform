"""Application-level authentication, account creation, and rate limiting."""

import os
import re
import time
from typing import Dict, List, Optional

from werkzeug.security import check_password_hash, generate_password_hash

from services.dynamodb_service import (
    ConflictError,
    DynamoDBServiceError,
    create_user_record,
    get_user_record,
)
from utils.validators import ValidationError

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW_SECONDS = 60
_FAILED_ATTEMPTS: Dict[str, List[float]] = {}

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]{2,63}(@[a-z0-9.-]+\.[a-z]{2,})?$")
SELF_REGISTER_ROLES = {"STUDENT", "FACULTY"}


def _build_demo_users() -> Dict[str, Dict[str, object]]:
    """Built-in demo accounts (fallback when not provisioned in DynamoDB)."""
    admin_pw = os.getenv("ADMIN_PASSWORD", "Admin@123")
    faculty_pw = os.getenv("FACULTY_PASSWORD", "Faculty@123")
    student_pw = os.getenv("STUDENT_PASSWORD", "Student@123")

    return {
        "admin": {
            "username": "admin",
            "display_name": "Academic Admin",
            "role": "ADMIN",
            "active": True,
            "password_hash": generate_password_hash(admin_pw),
        },
        "faculty": {
            "username": "faculty",
            "display_name": "Prof. Rao (CSE)",
            "role": "FACULTY",
            "active": True,
            "password_hash": generate_password_hash(faculty_pw),
        },
        "faculty2": {
            "username": "faculty2",
            "display_name": "Prof. Meera (IT)",
            "role": "FACULTY",
            "active": True,
            "password_hash": generate_password_hash(faculty_pw),
        },
        "student": {
            "username": "student",
            "display_name": "Nikhil (B.Tech CSE)",
            "role": "STUDENT",
            "active": True,
            "password_hash": generate_password_hash(student_pw),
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


def register_user(
    username: str,
    password: str,
    display_name: str,
    role: str = "STUDENT",
) -> Dict[str, str]:
    """Validate and persist a new Student or Faculty account in DynamoDB."""
    norm_user = (username or "").strip().lower()
    if not USERNAME_RE.fullmatch(norm_user):
        raise ValidationError(
            "Enter a valid username (3+ chars) or email address (e.g. name@gmail.com).",
            400,
            "INVALID_USERNAME",
        )
    if norm_user in DEMO_USERS:
        raise ConflictError("Username is already reserved.")

    clean_name = (display_name or "").strip()
    if len(clean_name) < 2 or len(clean_name) > 60:
        raise ValidationError("Display name must be 2 to 60 characters.", 400, "INVALID_NAME")

    if (
        not password
        or len(password) < 8
        or not re.search(r"\d", password)
        or not re.search(r"[^A-Za-z0-9\s]", password)
    ):
        raise ValidationError(
            "Password must be at least 8 characters and include at least 1 digit and 1 special character.",
            400,
            "WEAK_PASSWORD",
        )

    norm_role = (role or "STUDENT").strip().upper()
    if norm_role not in SELF_REGISTER_ROLES:
        raise ValidationError("Self-registration is limited to STUDENT or FACULTY accounts.", 403, "INVALID_ROLE")

    created = create_user_record(
        {
            "username": norm_user,
            "display_name": clean_name,
            "role": norm_role,
            "password_hash": generate_password_hash(password),
            "active": True,
        }
    )
    return {
        "username": created["username"],
        "display_name": created["display_name"],
        "role": created["role"],
    }


def authenticate_user(username: str, password: str) -> Optional[Dict[str, str]]:
    """Verify credentials against DynamoDB users first, then built-in demo accounts."""
    key = (username or "").strip().lower()
    if not key or not password:
        return None

    record = None
    try:
        record = get_user_record(key)
    except DynamoDBServiceError:
        record = None

    if record is None:
        record = DEMO_USERS.get(key)

    if not record or not record.get("active", True):
        return None
    if not check_password_hash(str(record["password_hash"]), password):
        return None
    return {
        "username": str(record["username"]),
        "display_name": str(record["display_name"]),
        "role": str(record["role"]),
    }
