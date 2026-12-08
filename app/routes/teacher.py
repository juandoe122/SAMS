from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import and_, func
from sqlalchemy.exc import IntegrityError

from ..extensions import db, login_manager
from ..face_recognition.service import MAX_IMAGE_BYTES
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
from ..services.recognition import recognize_frame
from ..utils.audit import log_action

bp = Blueprint("teacher", __name__, url_prefix="/teacher")

MANUAL_STATUSES = ("present", "late", "absent")
DEFAULT_LATE_AFTER_MINUTES = 15
MAX_LATE_AFTER_MINUTES = 180
MAX_NOTE_LENGTH = 200


@bp.before_request
def require_teacher():
    """Berlaku untuk SEMUA route di blueprint ini: hanya instruktur yang sudah login."""
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != "teacher":
        abort(403)


# ---------- helper ----------

def _get_teacher():
    teacher = db.session.scalar(db.select(Teacher).filter_by(user_id=current_user.id))
    if teacher is None:
        abort(403)
    return teacher


def _own_course_or_404(course_id, teacher):
    course = db.session.get(Course, course_id)
    if course is None or course.teacher_id != teacher.id:
        abort(404)  # 404 supaya keberadaan course milik orang lain tidak bocor
    return course


def _own_session_or_404(session_id, teacher, lock=False):
    """Sesi hanya bisa diakses instruktur pengampu course-nya."""
    stmt = (
        db.select(AttendanceSession)
        .join(Course, AttendanceSession.course_id == Course.id)
        .where(AttendanceSession.id == session_id, Course.teacher_id == teacher.id)
    )
    if lock:
        stmt = stmt.with_for_update(of=AttendanceSession)
    attendance_session = db.session.scalar(stmt)
    if attendance_session is None:
        abort(404)
    return attendance_session


# ---------- daftar course & mulai sesi ----------

@bp.get("/courses")
def courses():
    teacher = _get_teacher()
    course_list = db.session.scalars(
        db.select(Course).where(Course.teacher_id == teacher.id).order_by(Course.semester.desc(), Course.code)
    ).all()
    course_ids = [c.id for c in course_list]

    enrolled_counts = dict(
        db.session.execute(
            db.select(Enrollment.course_id, func.count(Enrollment.id))
            .where(Enrollment.course_id.in_(course_ids))
            .group_by(Enrollment.course_id)
        ).all()
    )
    open_sessions = {
        s.course_id: s
        for s in db.session.scalars(
            db.select(AttendanceSession).where(
                AttendanceSession.course_id.in_(course_ids), AttendanceSession.status == "open"
            )
        )
    }
    return render_template(
        "teacher/courses.html",
        courses=course_list,
        enrolled_counts=enrolled_counts,
        open_sessions=open_sessions,
        default_late=DEFAULT_LATE_AFTER_MINUTES,
        max_late=MAX_LATE_AFTER_MINUTES,
    )


@bp.post("/courses/<int:course_id>/sessions/start")
def session_start(course_id):
    teacher = _get_teacher()
    course = _own_course_or_404(course_id, teacher)

    if not course.is_active:
        flash("This course is inactive. Ask an administrator to activate it first.", "warning")
        return redirect(url_for("teacher.courses"))

    late_after = request.form.get("late_after", type=int)
    if late_after is None or not 0 <= late_after <= MAX_LATE_AFTER_MINUTES:
        flash(f"'Late after' must be a whole number of minutes between 0 and {MAX_LATE_AFTER_MINUTES}.", "danger")
        return redirect(url_for("teacher.courses"))

    existing = db.session.scalar(db.select(AttendanceSession).filter_by(course_id=course.id, status="open"))
    if existing is not None:
        flash("A session is already open for this course.", "info")
        return redirect(url_for("teacher.session_detail", session_id=existing.id))

    attendance_session = AttendanceSession(
        course_id=course.id, teacher_id=teacher.id, late_after_minutes=late_after
    )
    db.session.add(attendance_session)
    db.session.flush()
    log_action(
        "session.start",
        "attendance_session",
        attendance_session.id,
        {"course_id": course.id, "late_after_minutes": late_after},
    )
    try:
        db.session.commit()
    except IntegrityError:
        # Dijaga juga oleh database: satu course hanya boleh punya satu sesi terbuka.
        db.session.rollback()
        flash("A session is already open for this course.", "info")
        return redirect(url_for("teacher.courses"))

    flash(f"Session for {course.code} started.", "success")
    return redirect(url_for("teacher.session_detail", session_id=attendance_session.id))


@bp.get("/courses/<int:course_id>/sessions")
def course_sessions(course_id):
    teacher = _get_teacher()
    course = _own_course_or_404(course_id, teacher)
    sessions = db.session.scalars(
        db.select(AttendanceSession)
        .where(AttendanceSession.course_id == course.id)
        .order_by(AttendanceSession.started_at.desc())
        .limit(50)
    ).all()

    counts = {}
    if sessions:
        rows = db.session.execute(
            db.select(AttendanceRecord.session_id, AttendanceRecord.status, func.count(AttendanceRecord.id))
            .where(AttendanceRecord.session_id.in_([s.id for s in sessions]))
            .group_by(AttendanceRecord.session_id, AttendanceRecord.status)
        ).all()
        for session_id, status, number in rows:
            counts.setdefault(session_id, {})[status] = number

    return render_template("teacher/course_sessions.html", course=course, sessions=sessions, counts=counts)


# ---------- detail sesi, koreksi manual, akhiri sesi ----------


def _roster_context(attendance_session):
    """Data untuk tabel absensi. Dipakai halaman sesi dan potongan HTML hasil pengenalan wajah."""
    roster = db.session.execute(
        db.select(Student, User, AttendanceRecord)
        .select_from(Student)
        .join(User, Student.user_id == User.id)
        .join(Enrollment, Enrollment.student_id == Student.id)
        .outerjoin(
            AttendanceRecord,
            and_(AttendanceRecord.student_id == Student.id, AttendanceRecord.session_id == attendance_session.id),
        )
        .where(Enrollment.course_id == attendance_session.course_id)
        .order_by(User.full_name)
    ).all()

    counts = {"present": 0, "late": 0, "absent": 0, "needs_review": 0, "none": 0}
    for _student, _user, record in roster:
        counts[record.status if record is not None else "none"] += 1

    student_ids = [student.id for student, _user, _record in roster]
    face_enrolled = set()
    if student_ids:
        face_enrolled = set(
            db.session.scalars(
                db.select(FaceEnrollment.student_id).where(
                    FaceEnrollment.status == "active", FaceEnrollment.student_id.in_(student_ids)
                )
            )
        )

    return {
        "attendance_session": attendance_session,
        "roster": roster,
        "counts": counts,
        "face_enrolled": face_enrolled,
        "max_note": MAX_NOTE_LENGTH,
    }


@bp.get("/sessions/<int:session_id>")
def session_detail(session_id):
    teacher = _get_teacher()
    attendance_session = _own_session_or_404(session_id, teacher)
    config = current_app.config
    return render_template(
        "teacher/session.html",
        course=attendance_session.course,
        threshold=config["FACE_MATCH_THRESHOLD"],
        review_band=config["FACE_REVIEW_BAND"],
        validated=config["FACE_THRESHOLD_VALIDATED"],
        **_roster_context(attendance_session),
    )


@bp.post("/sessions/<int:session_id>/recognize")
def recognize(session_id):
    """Terima satu frame dari kamera browser dan catat absensi untuk wajah yang dikenali."""
    teacher = _get_teacher()
    # Kunci baris sesi supaya tidak berbenturan dengan 'End session'.
    attendance_session = _own_session_or_404(session_id, teacher, lock=True)
    if attendance_session.status != "open":
        db.session.rollback()
        return jsonify(ok=False, message="This session has ended."), 409

    upload = request.files.get("frame")
    if upload is None:
        db.session.rollback()
        return jsonify(ok=False, message="No image was received."), 400
    data = upload.stream.read(MAX_IMAGE_BYTES + 1)

    try:
        outcome = recognize_frame(attendance_session, data)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Face recognition failed")
        return jsonify(ok=False, message="Face processing failed. Please try again."), 500

    if outcome.invalid_image:
        return jsonify(ok=False, message="The image could not be read."), 400

    payload = {
        "ok": True,
        "gallery_students": outcome.gallery_students,
        "skipped_faces": outcome.skipped_faces,
        "faces": [
            {
                "kind": o.kind,
                "name": o.name,
                "status": o.status,
                "score": round(o.score, 3) if o.score is not None else None,
            }
            for o in outcome.outcomes
        ],
    }
    if outcome.changed:
        payload["roster_html"] = render_template("teacher/_roster.html", **_roster_context(attendance_session))
    return jsonify(payload)


@bp.post("/sessions/<int:session_id>/students/<int:student_id>/mark")
def mark(session_id, student_id):
    teacher = _get_teacher()
    attendance_session = _own_session_or_404(session_id, teacher)
    back = redirect(url_for("teacher.session_detail", session_id=attendance_session.id))

    new_status = request.form.get("status", "")
    note = request.form.get("note", "").strip()
    if new_status not in MANUAL_STATUSES:
        flash("Choose a valid status.", "danger")
        return back
    if len(note) > MAX_NOTE_LENGTH:
        flash(f"The note can be at most {MAX_NOTE_LENGTH} characters.", "danger")
        return back

    enrolled = db.session.scalar(
        db.select(Enrollment.id).filter_by(course_id=attendance_session.course_id, student_id=student_id)
    )
    if enrolled is None:
        abort(404)  # mahasiswa ini tidak terdaftar di course sesi ini

    record = db.session.scalar(
        db.select(AttendanceRecord).filter_by(session_id=attendance_session.id, student_id=student_id)
    )
    old = {
        "old_status": record.status if record else None,
        "old_method": record.method if record else None,
        "old_match_score": float(record.match_score) if record and record.match_score is not None else None,
    }

    if record is None:
        record = AttendanceRecord(session_id=attendance_session.id, student_id=student_id)
        db.session.add(record)
    record.status = new_status
    record.method = "manual"
    record.match_score = None
    record.note = note or None
    record.updated_by = current_user.id

    log_action(
        "attendance.manual",
        "attendance_session",
        attendance_session.id,
        {"student_id": student_id, "new_status": new_status, "note": note or None, **old},
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Could not save the change. Please try again.", "danger")
        return back

    flash("Attendance updated.", "success")
    return back


@bp.post("/sessions/<int:session_id>/end")
def session_end(session_id):
    teacher = _get_teacher()
    attendance_session = _own_session_or_404(session_id, teacher, lock=True)
    back = redirect(url_for("teacher.session_detail", session_id=attendance_session.id))

    if attendance_session.status != "open":
        flash("This session has already ended.", "info")
        return back

    enrolled_ids = set(
        db.session.scalars(
            db.select(Enrollment.student_id).where(Enrollment.course_id == attendance_session.course_id)
        )
    )
    recorded_ids = set(
        db.session.scalars(
            db.select(AttendanceRecord.student_id).where(AttendanceRecord.session_id == attendance_session.id)
        )
    )
    missing = sorted(enrolled_ids - recorded_ids)
    for student_id in missing:
        db.session.add(
            AttendanceRecord(
                session_id=attendance_session.id, student_id=student_id, status="absent", method="system"
            )
        )

    needs_review_left = db.session.scalar(
        db.select(func.count(AttendanceRecord.id)).where(
            AttendanceRecord.session_id == attendance_session.id, AttendanceRecord.status == "needs_review"
        )
    )

    attendance_session.status = "closed"
    attendance_session.ended_at = db.func.now()
    log_action(
        "session.end",
        "attendance_session",
        attendance_session.id,
        {"absent_marked": len(missing), "needs_review_left": needs_review_left},
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Could not end the session. Please try again.", "danger")
        return back

    flash(f"Session ended. {len(missing)} student(s) without a record were marked absent.", "success")
    return back