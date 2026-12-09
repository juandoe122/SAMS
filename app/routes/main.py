from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import Student, Teacher
from ..services import reports
from ..utils.decorators import roles_required
from ..utils.roles import home_endpoint_for

bp = Blueprint("main", __name__)

HISTORY_PAGE_SIZE = 20


def _parse_date(value):
    """Tanggal YYYY-MM-DD, atau None kalau kosong. ValueError kalau formatnya salah."""
    value = (value or "").strip()
    return date.fromisoformat(value) if value else None


@bp.get("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for(home_endpoint_for(current_user.role)))
    return redirect(url_for("auth.login"))


@bp.get("/admin")
@roles_required("admin")
def admin_dashboard():
    return render_template("dashboards/admin.html", stats=reports.admin_overview())


@bp.get("/teacher")
@roles_required("teacher")
def teacher_dashboard():
    teacher = db.session.scalar(db.select(Teacher).filter_by(user_id=current_user.id))
    if teacher is None:
        abort(403)
    return render_template("dashboards/teacher.html", overview=reports.teacher_overview(teacher.id))


@bp.get("/student")
@roles_required("student")
def student_dashboard():
    # Mahasiswa SELALU dicari dari akun yang sedang login. Tidak ada id mahasiswa di URL,
    # jadi tidak ada cara untuk membuka catatan mahasiswa lain.
    student = db.session.scalar(db.select(Student).filter_by(user_id=current_user.id))
    if student is None:
        abort(403)

    summary = reports.student_course_summary(student.id)
    allowed_course_ids = {row["id"] for row in summary}

    course_id = request.args.get("course", type=int)
    if course_id is not None and course_id not in allowed_course_ids:
        flash("The course filter was not valid and was ignored.", "warning")
        course_id = None

    raw_from = request.args.get("from_date", "")
    raw_to = request.args.get("to_date", "")
    try:
        date_from = _parse_date(raw_from)
        date_to = _parse_date(raw_to)
    except ValueError:
        flash("A date filter was not valid and was ignored.", "warning")
        date_from = date_to = None
        raw_from = raw_to = ""
    if date_from and date_to and date_from > date_to:
        flash("The start date is after the end date, so the date filter was ignored.", "warning")
        date_from = date_to = None
        raw_from = raw_to = ""

    page = request.args.get("page", 1, type=int)
    pagination = db.paginate(
        reports.student_history_stmt(student.id, course_id, date_from, date_to),
        page=page,
        per_page=HISTORY_PAGE_SIZE,
        error_out=False,
    )

    filter_args = {}
    if course_id is not None:
        filter_args["course"] = course_id
    if date_from is not None:
        filter_args["from_date"] = raw_from.strip()
    if date_to is not None:
        filter_args["to_date"] = raw_to.strip()

    return render_template(
        "dashboards/student.html",
        student=student,
        summary=summary,
        pagination=pagination,
        filter_args=filter_args,
        selected_course=course_id,
        from_date=raw_from.strip() if date_from else "",
        to_date=raw_to.strip() if date_to else "",
        face_enrolled=reports.has_active_face_enrollment(student.id),
    )