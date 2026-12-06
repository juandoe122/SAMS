from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from ..extensions import db

bp = Blueprint("health", __name__)


@bp.get("/health")
def health():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify(status="ok", database="connected")
    except Exception:
        # Detail error hanya masuk log server, tidak dikirim ke pengguna.
        current_app.logger.exception("Health check: koneksi database gagal")
        return jsonify(status="error", database="unavailable"), 503