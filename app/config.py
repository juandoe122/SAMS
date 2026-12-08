import os

from dotenv import load_dotenv

from .face_recognition.matcher import DEFAULT_MARGIN, DEFAULT_THRESHOLD

load_dotenv()


def _env_float(name, default, low, high):
    """Baca angka dari .env. Nilai yang salah menghentikan aplikasi, bukan diam-diam diganti."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a number, got {raw!r}") from None
    if not low <= value <= high:
        raise RuntimeError(f"{name} must be between {low} and {high}, got {value}")
    return value


def _env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Batas ukuran satu request (upload foto/frame): 8 MB.
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024

    # Parameter pencocokan wajah. Nilai default BELUM diukur pada data nyata SAMS.
    FACE_MATCH_THRESHOLD = _env_float("FACE_MATCH_THRESHOLD", DEFAULT_THRESHOLD, 0.0, 1.0)
    FACE_MATCH_MARGIN = _env_float("FACE_MATCH_MARGIN", DEFAULT_MARGIN, 0.0, 1.0)
    FACE_REVIEW_BAND = _env_float("FACE_REVIEW_BAND", 0.05, 0.0, 1.0)
    # Ubah jadi true hanya setelah evaluasi dijalankan dan hasilnya dicatat di docs/evaluation.md.
    FACE_THRESHOLD_VALIDATED = _env_bool("FACE_THRESHOLD_VALIDATED", False)