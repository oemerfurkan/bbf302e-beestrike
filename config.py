import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    DATABASE_URL = os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/beestrike"
    )
    # NFR-02: sessions expire after 30 minutes of inactivity.
    SESSION_TIMEOUT_MINUTES = 30
