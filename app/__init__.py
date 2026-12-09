from flask import Flask, render_template

from .config import Config
from .extensions import csrf, db, login_manager, migrate


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    if not app.config.get("SECRET_KEY") or not app.config.get("SQLALCHEMY_DATABASE_URI"):
        raise RuntimeError("SECRET_KEY dan DATABASE_URL harus diisi di file .env")

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "warning"
    login_manager.session_protection = "strong"

    from .models import User  # juga mendaftarkan semua model

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        # Akun yang dinonaktifkan otomatis keluar pada request berikutnya.
        if user is None or not user.is_active:
            return None
        return user

    @app.template_filter("localtime")
    def localtime(value, fmt="%Y-%m-%d %H:%M"):
        """Tampilkan waktu dalam zona waktu komputer yang menjalankan server."""
        return value.astimezone().strftime(fmt) if value else "-"

    from .routes.admin import bp as admin_bp
    from .routes.auth import bp as auth_bp
    from .routes.face import bp as face_bp
    from .routes.health import bp as health_bp
    from .routes.main import bp as main_bp
    from .routes.teacher import bp as teacher_bp
    from .routes.reports import bp as reports_bp

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(face_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(reports_bp)

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html"), 403

    return app