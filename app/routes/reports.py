import csv
import io
from dataclasses import dataclass
from datetime import date

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db, login_manager
from ..models import Course, Teacher
from ..services import reports
from ..utils.audit import log_action
from ..utils.csv_safe import safe_cell

bp = Blueprint("reports", __name__, url_prefix="/reports")

VIEWS = ("records", "students", "weekly")
STATUSES = ("present", "late", "absent", "needs_review")
PAGE_SIZE = 25
MAX_QUERY_LENGTH = 100
MAX_EXPORT_ROWS = 20000


@bp.before_request
def require_staff():
    """Hanya admin dan instruktur. Berlaku untuk SEMUA route di blueprint ini."""
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role not in ("admin", "teacher"):
        abort(403)


@dataclass
class ReportFilters:
    view: str
    course_id: int | None
    q: str
    status: str | None
    date_from: date | None
    date_to: date | None
    raw_from: str
    raw_to: str

    def query_args(self):
        args = {"view": self.view}
        if self.course_id is not None:
            args["course"] = self.course_id
        if self.q:
            args["q"] = self.q
        if self.status:
            args["status"] = self.status
        if self.date_from is not None:
            args["from_date"] = self.raw_from
        if self.date_to is not None:
            args["to_date"] = self.raw_to
        return args


# ---------- helper ----------

def _allowed_courses():
    """Admin: semua course. Instruktur: HANYA course miliknya."""
    stmt = db.select(Course).order_by(Course.semester.desc(), Course.code)
    if current_user.role == "teacher":
        teacher = db.session.scalar(db.select(Teacher).filter_by(user_id=current_user.id))
        if teacher is None:
            abort(403)
        stmt = stmt.where(Course.teacher_id == teacher.id)
    return db.session.scalars(stmt).all()


def _parse_filters(allowed_ids, warn=True):
    def note(message):
        if warn:
            flash(message, "warning")

    view = request.args.get("view", "records")
    if view not in VIEWS:
        view = "records"

    course_id = request.args.get("course", type=int)
    if course_id is not None and course_id not in allowed_ids:
        note("The course filter was not valid and was ignored.")
        course_id = None

    q = request.args.get("q", "").strip()[:MAX_QUERY_LENGTH]

    status = request.args.get("status", "")
    status = status if (view == "records" and status in STATUSES) else None

    raw_from = request.args.get("from_date", "").strip()
    raw_to = request.args.get("to_date", "").strip()
    try:
        date_from = date.fromisoformat(raw_from) if raw_from else None
        date_to = date.fromisoformat(raw_to) if raw_to else None
    except ValueError:
        note("A date filter was not valid and was ignored.")
        date_from = date_to = None
        raw_from = raw_to = ""
    if date_from and date_to and date_from > date_to:
        note("The start date is after the end date, so the date filter was ignored.")
        date_from = date_to = None
        raw_from = raw_to = ""

    return ReportFilters(view, course_id, q, status, date_from, date_to, raw_from, raw_to)


def _scope_ids(filters, allowed_ids):
    return [filters.course_id] if filters.course_id is not None else sorted(allowed_ids)


def _percent(rate):
    return "" if rate is None else round(rate * 100, 1)


def _local(value, fmt="%Y-%m-%d %H:%M:%S"):
    return value.astimezone().strftime(fmt) if value else ""


# ---------- halaman laporan ----------

@bp.get("")
def report():
    courses = _allowed_courses()
    allowed_ids = {c.id for c in courses}
    filters = _parse_filters(allowed_ids)
    scope = _scope_ids(filters, allowed_ids)

    pagination = None
    rows = []
    if filters.view == "records":
        page = request.args.get("page", 1, type=int)
        pagination = db.paginate(
            reports.report_records_stmt(scope, filters.q, filters.status, filters.date_from, filters.date_to),
            page=page,
            per_page=PAGE_SIZE,
            error_out=False,
        )
    elif filters.view == "students":
        rows = reports.report_student_summary(scope, filters.q, filters.date_from, filters.date_to)
    else:
        rows = reports.report_weekly(scope, filters.q, filters.date_from, filters.date_to)

    return render_template(
        "reports/report.html",
        courses=courses,
        filters=filters,
        args=filters.query_args(),
        pagination=pagination,
        rows=rows,
        statuses=STATUSES,
    )


# ---------- ekspor CSV ----------

@bp.get("/export.csv")
def export():
    courses = _allowed_courses()
    allowed_ids = {c.id for c in courses}
    filters = _parse_filters(allowed_ids, warn=False)
    scope = _scope_ids(filters, allowed_ids)

    if filters.view == "records":
        stmt = reports.report_records_stmt(scope, filters.q, filters.status, filters.date_from, filters.date_to)
        records = db.session.scalars(stmt.limit(MAX_EXPORT_ROWS + 1)).unique().all()
        if len(records) > MAX_EXPORT_ROWS:
            flash(f"Too many rows to export (limit {MAX_EXPORT_ROWS}). Narrow the filters and try again.", "warning")
            return redirect(url_for("reports.report", **filters.query_args()))
        header = [
            "Date", "Course code", "Course name", "Semester", "Student number", "Student name",
            "Status", "Recorded at", "Method", "Session status", "Note",
        ]
        rows = [
            [
                r.session.session_date.strftime("%Y-%m-%d"),
                r.session.course.code,
                r.session.course.name,
                r.session.course.semester,
                r.student.student_number,
                r.student.user.full_name,
                r.status,
                _local(r.recorded_at),
                r.method,
                r.session.status,
                r.note or "",
            ]
            for r in records
        ]
    elif filters.view == "students":
        data = reports.report_student_summary(scope, filters.q, filters.date_from, filters.date_to)
        header = [
            "Course code", "Course name", "Semester", "Student number", "Student name",
            "Sessions", "Present", "Late", "Absent", "Needs review", "Attendance %",
        ]
        rows = [
            [d["code"], d["name"], d["semester"], d["student_number"], d["full_name"], d["total"],
             d["present"], d["late"], d["absent"], d["needs_review"], _percent(d["rate"])]
            for d in data
        ]
    else:
        data = reports.report_weekly(scope, filters.q, filters.date_from, filters.date_to)
        header = [
            "Week starting (Monday)", "Course code", "Course name", "Semester",
            "Sessions", "Present", "Late", "Absent", "Needs review", "Attendance %",
        ]
        rows = [
            [d["week_start"].strftime("%Y-%m-%d"), d["code"], d["name"], d["semester"], d["sessions"],
             d["present"], d["late"], d["absent"], d["needs_review"], _percent(d["rate"])]
            for d in data
        ]

    # Jejak audit: siapa mengekspor apa. Teks pencarian tidak dicatat karena bisa berisi nama mahasiswa.
    log_action(
        "report.export",
        "report",
        None,
        {
            "view": filters.view,
            "course_id": filters.course_id,
            "student_filter": bool(filters.q),
            "status": filters.status,
            "from_date": filters.date_from.isoformat() if filters.date_from else None,
            "to_date": filters.date_to.isoformat() if filters.date_to else None,
            "rows": len(rows),
        },
    )
    db.session.commit()

    buffer = io.StringIO()
    buffer.write("\ufeff")  # BOM supaya Excel di Windows membaca UTF-8 dengan benar
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe_cell(value) for value in row])

    filename = f"sams_report_{filters.view}_{date.today():%Y%m%d}.csv"
    response = Response(buffer.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response