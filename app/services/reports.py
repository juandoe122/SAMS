"""Query ringkasan untuk dashboard. Semua angka kehadiran hanya menghitung sesi yang SUDAH DITUTUP."""
from datetime import date

from sqlalchemy import Integer, and_, cast, extract, func, literal_column, or_
from sqlalchemy.orm import contains_eager

from ..extensions import db
from ..models import (
    AttendanceRecord,
    AttendanceSession,
    Course,
    Enrollment,
    FaceEnrollment,
    Student,
    Teacher,
    User,
)
from ..utils.attendance_rules import attendance_rate, week_start


def _count(stmt):
    return db.session.scalar(stmt) or 0


# ---------- mahasiswa ----------

def student_course_summary(student_id):
    """Ringkasan per course untuk SATU mahasiswa (id berasal dari akun yang login, bukan dari URL)."""
    status_count = lambda status: func.count(AttendanceRecord.id).filter(AttendanceRecord.status == status)  # noqa: E731
    rows = db.session.execute(
        db.select(
            Course.id,
            Course.code,
            Course.name,
            Course.semester,
            func.count(AttendanceRecord.id).label("counted"),
            status_count("present").label("present"),
            status_count("late").label("late"),
            status_count("absent").label("absent"),
            status_count("needs_review").label("needs_review"),
        )
        .select_from(Enrollment)
        .join(Course, Enrollment.course_id == Course.id)
        .outerjoin(
            AttendanceSession,
            and_(AttendanceSession.course_id == Course.id, AttendanceSession.status == "closed"),
        )
        .outerjoin(
            AttendanceRecord,
            and_(AttendanceRecord.session_id == AttendanceSession.id, AttendanceRecord.student_id == student_id),
        )
        .where(Enrollment.student_id == student_id)
        .group_by(Course.id)
        .order_by(Course.semester.desc(), Course.code)
    ).all()

    return [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "semester": r.semester,
            "counted": r.counted,
            "present": r.present,
            "late": r.late,
            "absent": r.absent,
            "needs_review": r.needs_review,
            "rate": attendance_rate(r.present, r.late, r.absent),
        }
        for r in rows
    ]


def student_history_stmt(student_id, course_id=None, date_from=None, date_to=None):
    stmt = (
        db.select(AttendanceRecord)
        .join(AttendanceRecord.session)
        .join(AttendanceSession.course)
        .options(contains_eager(AttendanceRecord.session).contains_eager(AttendanceSession.course))
        .where(AttendanceRecord.student_id == student_id)
        .order_by(AttendanceSession.started_at.desc(), AttendanceRecord.id.desc())
    )
    if course_id is not None:
        stmt = stmt.where(AttendanceSession.course_id == course_id)
    if date_from is not None:
        stmt = stmt.where(AttendanceSession.session_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(AttendanceSession.session_date <= date_to)
    return stmt


def has_active_face_enrollment(student_id):
    return (
        db.session.scalar(
            db.select(FaceEnrollment.id).filter_by(student_id=student_id, status="active").limit(1)
        )
        is not None
    )


# ---------- instruktur ----------

def teacher_overview(teacher_id):
    courses = db.session.scalars(
        db.select(Course).where(Course.teacher_id == teacher_id).order_by(Course.semester.desc(), Course.code)
    ).all()
    ids = [c.id for c in courses]
    empty = {"courses": [], "recent": [], "recent_counts": {}, "open_total": 0, "pending_total": 0}
    if not ids:
        return empty

    enrolled = dict(
        db.session.execute(
            db.select(Enrollment.course_id, func.count(Enrollment.id))
            .where(Enrollment.course_id.in_(ids))
            .group_by(Enrollment.course_id)
        ).all()
    )
    closed = dict(
        db.session.execute(
            db.select(AttendanceSession.course_id, func.count(AttendanceSession.id))
            .where(AttendanceSession.course_id.in_(ids), AttendanceSession.status == "closed")
            .group_by(AttendanceSession.course_id)
        ).all()
    )

    totals = {}
    for course_id, status, number in db.session.execute(
        db.select(AttendanceSession.course_id, AttendanceRecord.status, func.count(AttendanceRecord.id))
        .select_from(AttendanceRecord)
        .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .where(AttendanceSession.course_id.in_(ids), AttendanceSession.status == "closed")
        .group_by(AttendanceSession.course_id, AttendanceRecord.status)
    ).all():
        totals.setdefault(course_id, {})[status] = number

    pending = dict(
        db.session.execute(
            db.select(AttendanceSession.course_id, func.count(AttendanceRecord.id))
            .select_from(AttendanceRecord)
            .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
            .where(AttendanceSession.course_id.in_(ids), AttendanceRecord.status == "needs_review")
            .group_by(AttendanceSession.course_id)
        ).all()
    )
    open_sessions = {
        s.course_id: s
        for s in db.session.scalars(
            db.select(AttendanceSession).where(AttendanceSession.course_id.in_(ids), AttendanceSession.status == "open")
        )
    }

    recent = db.session.scalars(
        db.select(AttendanceSession)
        .where(AttendanceSession.course_id.in_(ids))
        .order_by(AttendanceSession.started_at.desc())
        .limit(10)
    ).all()
    recent_counts = {}
    if recent:
        for session_id, status, number in db.session.execute(
            db.select(AttendanceRecord.session_id, AttendanceRecord.status, func.count(AttendanceRecord.id))
            .where(AttendanceRecord.session_id.in_([s.id for s in recent]))
            .group_by(AttendanceRecord.session_id, AttendanceRecord.status)
        ).all():
            recent_counts.setdefault(session_id, {})[status] = number

    course_rows = []
    for course in courses:
        t = totals.get(course.id, {})
        course_rows.append(
            {
                "course": course,
                "students": enrolled.get(course.id, 0),
                "closed": closed.get(course.id, 0),
                "rate": attendance_rate(t.get("present", 0), t.get("late", 0), t.get("absent", 0)),
                "pending": pending.get(course.id, 0),
                "open_session": open_sessions.get(course.id),
            }
        )

    return {
        "courses": course_rows,
        "recent": recent,
        "recent_counts": recent_counts,
        "open_total": len(open_sessions),
        "pending_total": sum(pending.values()),
    }


# ---------- admin ----------

def admin_overview():
    start = week_start(date.today())
    return {
        "students": _count(
            db.select(func.count(Student.id)).select_from(Student).join(User, Student.user_id == User.id)
            .where(User.is_active.is_(True))
        ),
        "teachers": _count(
            db.select(func.count(Teacher.id)).select_from(Teacher).join(User, Teacher.user_id == User.id)
            .where(User.is_active.is_(True))
        ),
        "courses": _count(db.select(func.count(Course.id)).where(Course.is_active.is_(True))),
        "enrollments": _count(db.select(func.count(Enrollment.id))),
        "face_enrolled": _count(db.select(func.count(FaceEnrollment.id)).where(FaceEnrollment.status == "active")),
        "open_sessions": _count(db.select(func.count(AttendanceSession.id)).where(AttendanceSession.status == "open")),
        "sessions_this_week": _count(
            db.select(func.count(AttendanceSession.id)).where(AttendanceSession.session_date >= start)
        ),
        "needs_review": _count(
            db.select(func.count(AttendanceRecord.id)).where(AttendanceRecord.status == "needs_review")
        ),
        "week_start": start,
    }

# ---------- laporan (instruktur dan admin) ----------

def escape_like(text):
    """Escape karakter khusus LIKE supaya input pencarian diperlakukan sebagai teks biasa."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _status_count(status):
    return func.count(AttendanceRecord.id).filter(AttendanceRecord.status == status)


def _apply_report_filters(stmt, course_ids, q, date_from, date_to):
    """Filter bersama. `course_ids` SUDAH dibatasi sesuai peran oleh pemanggil (instruktur: course miliknya)."""
    stmt = stmt.where(AttendanceSession.course_id.in_(course_ids))
    if q:
        like = f"%{escape_like(q)}%"
        stmt = stmt.where(
            or_(
                User.full_name.ilike(like, escape="\\"),
                User.email.ilike(like, escape="\\"),
                Student.student_number.ilike(like, escape="\\"),
            )
        )
    if date_from is not None:
        stmt = stmt.where(AttendanceSession.session_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(AttendanceSession.session_date <= date_to)
    return stmt


def report_records_stmt(course_ids, q=None, status=None, date_from=None, date_to=None):
    """Satu baris per catatan absensi (termasuk sesi yang masih berjalan)."""
    stmt = (
        db.select(AttendanceRecord)
        .join(AttendanceRecord.session)
        .join(AttendanceSession.course)
        .join(AttendanceRecord.student)
        .join(Student.user)
        .options(
            contains_eager(AttendanceRecord.session).contains_eager(AttendanceSession.course),
            contains_eager(AttendanceRecord.student).contains_eager(Student.user),
        )
        .order_by(AttendanceSession.started_at.desc(), User.full_name, AttendanceRecord.id)
    )
    stmt = _apply_report_filters(stmt, course_ids, q, date_from, date_to)
    if status:
        stmt = stmt.where(AttendanceRecord.status == status)
    return stmt


def _summary_row(mapping, rate_source):
    row = dict(mapping)
    row["rate"] = attendance_rate(rate_source.present, rate_source.late, rate_source.absent)
    return row


def report_student_summary(course_ids, q=None, date_from=None, date_to=None):
    """Satu baris per (mahasiswa, course). Hanya sesi yang sudah ditutup."""
    stmt = (
        db.select(
            Student.student_number,
            User.full_name,
            Course.code,
            Course.name,
            Course.semester,
            func.count(AttendanceRecord.id).label("total"),
            _status_count("present").label("present"),
            _status_count("late").label("late"),
            _status_count("absent").label("absent"),
            _status_count("needs_review").label("needs_review"),
        )
        .select_from(AttendanceRecord)
        .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .join(Course, AttendanceSession.course_id == Course.id)
        .join(Student, AttendanceRecord.student_id == Student.id)
        .join(User, Student.user_id == User.id)
        .where(AttendanceSession.status == "closed")
        .group_by(Student.id, User.id, Course.id)
        .order_by(Course.code, User.full_name)
    )
    stmt = _apply_report_filters(stmt, course_ids, q, date_from, date_to)
    return [_summary_row(r._mapping, r) for r in db.session.execute(stmt).all()]


def _week_start_expression():
    """Tanggal Senin dari session_date. Dihitung di database tanpa parameter bind supaya SELECT dan GROUP BY identik."""
    isodow = cast(extract("isodow", AttendanceSession.session_date), Integer)
    return AttendanceSession.session_date - (isodow - literal_column("1"))


def report_weekly(course_ids, q=None, date_from=None, date_to=None):
    """Satu baris per (minggu, course). Hanya sesi yang sudah ditutup."""
    week = _week_start_expression()
    stmt = (
        db.select(
            week.label("week_start"),
            Course.code,
            Course.name,
            Course.semester,
            func.count(func.distinct(AttendanceSession.id)).label("sessions"),
            _status_count("present").label("present"),
            _status_count("late").label("late"),
            _status_count("absent").label("absent"),
            _status_count("needs_review").label("needs_review"),
        )
        .select_from(AttendanceRecord)
        .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .join(Course, AttendanceSession.course_id == Course.id)
        .join(Student, AttendanceRecord.student_id == Student.id)
        .join(User, Student.user_id == User.id)
        .where(AttendanceSession.status == "closed")
        .group_by(week, Course.id)
        .order_by(week.desc(), Course.code)
    )
    stmt = _apply_report_filters(stmt, course_ids, q, date_from, date_to)
    return [_summary_row(r._mapping, r) for r in db.session.execute(stmt).all()]