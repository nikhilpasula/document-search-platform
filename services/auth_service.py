"""Application-level authentication and demo user store."""

import os
from typing import Dict, Optional

from werkzeug.security import check_password_hash, generate_password_hash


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
