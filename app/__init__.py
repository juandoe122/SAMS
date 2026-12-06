from flask import Flask

from .config import Config
from .extensions import db, migrate


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    if not app.config.get("SECRET_KEY") or not app.config.get("SQLALCHEMY_DATABASE_URI"):
        raise RuntimeError("SECRET_KEY dan DATABASE_URL harus diisi di file .env")

    db.init_app(app)
    migrate.init_app(app, db)

    from . import models

    from .routes.health import bp as health_bp

    app.register_blueprint(health_bp)

    return app