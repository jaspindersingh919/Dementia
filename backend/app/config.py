import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_JWT_SECRET_FILE = BASE_DIR / ".jwt_secret"
_MIN_SECRET_LENGTH = 32


def _load_jwt_secret() -> str:
    """
    Resolve the JWT signing secret.

    - If JWT_SECRET_KEY is set, it must be at least 32 characters.
    - In production (ATTI_ENV=production) the env var is mandatory.
    - Otherwise (local development) a random secret is generated once and
      persisted to backend/.jwt_secret (git-ignored) so tokens survive restarts.

    An empty or weak secret would let anyone forge tokens, so we never fall back to one.
    """
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if secret:
        if len(secret) < _MIN_SECRET_LENGTH:
            raise RuntimeError(
                f"JWT_SECRET_KEY must be at least {_MIN_SECRET_LENGTH} characters long."
            )
        return secret

    if os.getenv("ATTI_ENV", "development").lower() == "production":
        raise RuntimeError("JWT_SECRET_KEY must be set when ATTI_ENV=production.")

    if _JWT_SECRET_FILE.exists():
        stored = _JWT_SECRET_FILE.read_text(encoding="utf-8").strip()
        if len(stored) >= _MIN_SECRET_LENGTH:
            return stored

    generated = secrets.token_urlsafe(48)
    _JWT_SECRET_FILE.write_text(generated, encoding="utf-8")
    return generated

class Settings:
    PROJECT_NAME: str = "ATTI — Dementia Memory Assistant"
    VERSION: str = "1.0.0"
    API_PREFIX: str = "/api"

    # SQLite Database file location
    _database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR}/atti.db")
    DATABASE_URL: str = (
        _database_url.replace("postgres://", "postgresql://", 1)
        if _database_url.startswith("postgres://")
        else _database_url
    )

    # LLM Settings (optional Gemini rephrasing; built-in offline engine otherwise)
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
    LLM_TIMEOUT_SECONDS: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "6"))

    # Patient Profile
    DEFAULT_PATIENT_NAME: str = os.getenv("PATIENT_NAME", "Meera Sharma")
    DEFAULT_PATIENT_CALL_SIGN: str = os.getenv("PATIENT_CALL_SIGN", "Meera")
    CAREGIVER_NAME: str = os.getenv("CAREGIVER_NAME", "Ananya Sharma")
    # Public URL used for QR codes; Render sets RENDER_EXTERNAL_URL automatically.
    PUBLIC_APP_URL: str = os.getenv("PUBLIC_APP_URL", "") or os.getenv("RENDER_EXTERNAL_URL", "")

    # Built React app to serve from FastAPI (single-service deploys). Unset or missing = API only.
    FRONTEND_DIST: str = os.getenv("FRONTEND_DIST", str(BASE_DIR.parent / "frontend" / "dist"))

    # Dementia Response Tone & Safety
    FALLBACK_MESSAGE: str = "I am not sure — would you like me to ask your daughter Ananya Sharma?"
    MAX_SENTENCES_PER_RESPONSE: int = 2

    # JWT & Session Security
    JWT_SECRET_KEY: str = _load_jwt_secret()
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "15"))
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
    COOKIE_SECURE: bool = os.getenv("COOKIE_SECURE", "False").lower() in ("true", "1", "t")
    COOKIE_SAMESITE: str = os.getenv("COOKIE_SAMESITE", "lax")

settings = Settings()
