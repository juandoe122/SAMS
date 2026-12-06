from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user

from ..utils.decorators import roles_required
from ..utils.roles import home_endpoint_for

bp = Blueprint("main", __name__)


@bp.get("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for(home_endpoint_for(current_user.role)))
    return redirect(url_for("auth.login"))


@bp.get("/admin")
@roles_required("admin")
def admin_dashboard():
    return render_template("dashboard.html", title="Administrator Dashboard")


@bp.get("/teacher")
@roles_required("teacher")
def teacher_dashboard():
    return render_template("dashboard.html", title="Teacher Dashboard")


@bp.get("/student")
@roles_required("student")
def student_dashboard():
    return render_template("dashboard.html", title="Student Dashboard")