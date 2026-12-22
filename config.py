import json
import os

from dotenv import load_dotenv

load_dotenv()

_DEFAULT_ADMINS = [
    {
        "username": "admin_user",
        "email": "admin@beestrike.com",
        "password": "Test1234!",
    },
]


def _load_bootstrap_admins() -> list[dict[str, str]]:
    """Load initial bootstrap admin accounts from BOOTSTRAP_ADMINS JSON or defaults."""
    raw = (os.environ.get("BOOTSTRAP_ADMINS") or "").strip()
    if not raw:
        return [dict(item) for item in _DEFAULT_ADMINS]
    parsed = json.loads(raw)
    if not isinstance(parsed, list):
        raise ValueError("BOOTSTRAP_ADMINS must be a JSON array of {username, password} objects.")
    return parsed


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    DATABASE_URL = os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/beestrike"
    )
    # NFR-02: sessions expire after 30 minutes of inactivity.
    SESSION_TIMEOUT_MINUTES = 30
    # Initial bootstrap administrator accounts: [{username, password, email?}, ...]
    # Their 'admin' and 'organizer' roles are inserted with granted_by = NULL
    # and cannot be revoked or deactivated through the application.
    ADMINS = _load_bootstrap_admins()
