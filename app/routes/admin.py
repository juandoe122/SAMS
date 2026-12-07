from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from ..extensions import db, login_manager
from ..forms.admin import CourseForm, EnrollmentForm, PersonForm
from ..forms.face import DeleteFaceForm
from ..models import Course, Enrollment, FaceEnrollment, Student, Teacher, User
from ..services.face_data import count_templates, delete_face_enrollment
from ..utils.audit import log_action

bp = Blueprint("admin", __name__, url_prefix="/admin")

PEOPLE = {
    "student": {
        "profile": Student,
        "number_attr": "student_number",
        "number_label": "Student number",
        "title": "Students",
        "singular": "Student",
        "endpoint": "admin.students",
        "create_endpoint": "admin.student_create",
        "edit_endpoint": "admin.student_edit",
        "toggle_endpoint": "admin.student_toggle",
    },
    "teacher": {
        "profile": Teacher,
        "number_attr": "teacher_number",
        "number_label": "Teacher number",
        "title": "Teachers",
        "singular": "Teacher",
        "endpoint": "admin.teachers",
        "create_endpoint": "admin.teacher_create",
        "edit_endpoint": "admin.teacher_edit",
        "toggle_endpoint": "admin.teacher_toggle",
    },
}


@bp.before_request
def require_admin():
    """Berlaku untuk SEMUA route di blueprint ini."""
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != "admin":
        abort(403)


# ---------- helper ----------

def _escape_like(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _email_taken(email, exclude_user_id=None):
    stmt = db.select(User.id).where(User.email == email)
    if exclude_user_id is not None:
        stmt = stmt.where(User.id != exclude_user_id)
    return db.session.scalar(stmt) is not None


def _number_taken(cfg, number, exclude_profile_id=None):
    profile_model = cfg["profile"]
    column = getattr(profile_model, cfg["number_attr"])
    stmt = db.select(profile_model.id).where(column == number)
    if exclude_profile_id is not None:
        stmt = stmt.where(profile_model.id != exclude_profile_id)
    return db.session.scalar(stmt) is not None


def _check_unique(form, cfg, exclude_user_id=None, exclude_profile_id=None):
    """Tambahkan pesan error ke form kalau email/nomor sudah dipakai. True kalau aman."""
    ok = True
    if _email_taken(form.email.data.strip().lower(), exclude_user_id):
        form.email.errors.append("This email is already registered.")
        ok = False
    if _number_taken(cfg, form.number.data.strip(), exclude_profile_id):
        form.number.errors.append(f"This {cfg['number_label'].lower()} is already registered.")
        ok = False
    return ok


# ---------- logika bersama untuk student & teacher ----------

def _list_people(role):
    cfg = PEOPLE[role]
    profile_model = cfg["profile"]
    q = request.args.get("q", "").strip()

    stmt = (
        db.select(profile_model)
        .join(User, profile_model.user_id == User.id)
        .order_by(User.full_name)
    )
    if q:
        like = f"%{_escape_like(q)}%"
        number_column = getattr(profile_model, cfg["number_attr"])
        stmt = stmt.where(
            or_(
                User.full_name.ilike(like, escape="\\"),
                User.email.ilike(like, escape="\\"),
                number_column.ilike(like, escape="\\"),
            )
        )
    rows = db.session.scalars(stmt).all()
    face_enrolled = None  # hanya diisi untuk daftar student
    if role == "student":
        face_enrolled = set(
            db.session.scalars(db.select(FaceEnrollment.student_id).where(FaceEnrollment.status == "active"))
        )
    return render_template("admin/people_list.html", cfg=cfg, rows=rows, q=q, face_enrolled=face_enrolled)


def _create_person(role):
    cfg = PEOPLE[role]
    form = PersonForm(is_new=True, number_label=cfg["number_label"])

    if form.validate_on_submit() and _check_unique(form, cfg):
        user = User(
            email=form.email.data.strip().lower(),
            full_name=form.full_name.data.strip(),
            role=role,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()
        db.session.add(cfg["profile"](user_id=user.id, **{cfg["number_attr"]: form.number.data.strip()}))
        log_action("user.create", "user", user.id, {"role": role, "email": user.email})
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Could not save because the data conflicts with an existing record.", "danger")
        else:
            flash(f"{cfg['singular']} {user.full_name} was created.", "success")
            return redirect(url_for(cfg["endpoint"]))

    return render_template(
        "admin/person_form.html", form=form, cfg=cfg, mode="create", heading=f"Add {cfg['singular'].lower()}"
    )


def _edit_person(role, profile_id):
    cfg = PEOPLE[role]
    profile = db.get_or_404(cfg["profile"], profile_id)
    user = profile.user
    form = PersonForm(
        is_new=False,
        number_label=cfg["number_label"],
        data={
            "full_name": user.full_name,
            "email": user.email,
            "number": getattr(profile, cfg["number_attr"]),
        },
    )

    if form.validate_on_submit() and _check_unique(
        form, cfg, exclude_user_id=user.id, exclude_profile_id=profile.id
    ):
        user.full_name = form.full_name.data.strip()
        user.email = form.email.data.strip().lower()
        setattr(profile, cfg["number_attr"], form.number.data.strip())
        password_changed = bool(form.password.data)
        if password_changed:
            user.set_password(form.password.data)
        log_action("user.update", "user", user.id, {"role": role, "password_changed": password_changed})
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Could not save because the data conflicts with an existing record.", "danger")
        else:
            flash(f"{cfg['singular']} {user.full_name} was updated.", "success")
            return redirect(url_for(cfg["endpoint"]))

    return render_template(
        "admin/person_form.html", form=form, cfg=cfg, mode="edit", heading=f"Edit {cfg['singular'].lower()}"
    )


def _toggle_person(role, profile_id):
    cfg = PEOPLE[role]
    profile = db.get_or_404(cfg["profile"], profile_id)
    user = profile.user
    user.is_active = not user.is_active
    log_action("user.activate" if user.is_active else "user.deactivate", "user", user.id, {"role": role})
    db.session.commit()
    state = "activated" if user.is_active else "deactivated"
    flash(f"{user.full_name} was {state}.", "success")
    return redirect(url_for(cfg["endpoint"]))


# ---------- route: students ----------

@bp.get("/students")
def students():
    return _list_people("student")


@bp.route("/students/new", methods=["GET", "POST"])
def student_create():
    return _create_person("student")


@bp.route("/students/<int:profile_id>/edit", methods=["GET", "POST"])
def student_edit(profile_id):
    return _edit_person("student", profile_id)


@bp.post("/students/<int:profile_id>/toggle")
def student_toggle(profile_id):
    return _toggle_person("student", profile_id)


# ---------- route: teachers ----------

@bp.get("/teachers")
def teachers():
    return _list_people("teacher")


@bp.route("/teachers/new", methods=["GET", "POST"])
def teacher_create():
    return _create_person("teacher")


@bp.route("/teachers/<int:profile_id>/edit", methods=["GET", "POST"])
def teacher_edit(profile_id):
    return _edit_person("teacher", profile_id)


@bp.post("/teachers/<int:profile_id>/toggle")
def teacher_toggle(profile_id):
    return _toggle_person("teacher", profile_id)


# ---------- courses ----------

def _teacher_choices(current_teacher_id=None):
    """Instruktur aktif; ditambah instruktur course ini sekarang (walau sudah nonaktif)."""
    condition = User.is_active.is_(True)
    if current_teacher_id is not None:
        condition = or_(condition, Teacher.id == current_teacher_id)
    stmt = (
        db.select(Teacher)
        .join(User, Teacher.user_id == User.id)
        .where(condition)
        .order_by(User.full_name)
    )
    teachers = db.session.scalars(stmt).all()
    return [(t.id, f"{t.user.full_name} ({t.teacher_number})") for t in teachers]


def _course_taken(code, semester, exclude_id=None):
    stmt = db.select(Course.id).where(Course.code == code, Course.semester == semester)
    if exclude_id is not None:
        stmt = stmt.where(Course.id != exclude_id)
    return db.session.scalar(stmt) is not None


@bp.get("/courses")
def courses():
    q = request.args.get("q", "").strip()
    stmt = (
        db.select(Course)
        .join(Teacher, Course.teacher_id == Teacher.id)
        .join(User, Teacher.user_id == User.id)
        .order_by(Course.semester.desc(), Course.code)
    )
    if q:
        like = f"%{_escape_like(q)}%"
        stmt = stmt.where(
            or_(
                Course.code.ilike(like, escape="\\"),
                Course.name.ilike(like, escape="\\"),
                Course.semester.ilike(like, escape="\\"),
                User.full_name.ilike(like, escape="\\"),
            )
        )
    rows = db.session.scalars(stmt).all()
    return render_template("admin/courses_list.html", rows=rows, q=q)


@bp.route("/courses/new", methods=["GET", "POST"])
def course_create():
    form = CourseForm()
    form.teacher_id.choices = _teacher_choices()

    if form.validate_on_submit():
        code = form.code.data.strip().upper()
        semester = form.semester.data.strip()
        if _course_taken(code, semester):
            form.code.errors.append("This course code already exists for that semester.")
        else:
            course = Course(
                code=code,
                name=form.name.data.strip(),
                semester=semester,
                teacher_id=form.teacher_id.data,
            )
            db.session.add(course)
            db.session.flush()
            log_action(
                "course.create",
                "course",
                course.id,
                {"code": code, "semester": semester, "teacher_id": course.teacher_id},
            )
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Could not save because the data conflicts with an existing record.", "danger")
            else:
                flash(f"Course {code} was created.", "success")
                return redirect(url_for("admin.courses"))

    return render_template("admin/course_form.html", form=form, heading="Add course")


@bp.route("/courses/<int:course_id>/edit", methods=["GET", "POST"])
def course_edit(course_id):
    course = db.get_or_404(Course, course_id)
    form = CourseForm(
        data={
            "code": course.code,
            "name": course.name,
            "semester": course.semester,
            "teacher_id": course.teacher_id,
        }
    )
    form.teacher_id.choices = _teacher_choices(current_teacher_id=course.teacher_id)

    if form.validate_on_submit():
        code = form.code.data.strip().upper()
        semester = form.semester.data.strip()
        if _course_taken(code, semester, exclude_id=course.id):
            form.code.errors.append("This course code already exists for that semester.")
        else:
            course.code = code
            course.name = form.name.data.strip()
            course.semester = semester
            course.teacher_id = form.teacher_id.data
            log_action(
                "course.update",
                "course",
                course.id,
                {"code": code, "semester": semester, "teacher_id": course.teacher_id},
            )
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Could not save because the data conflicts with an existing record.", "danger")
            else:
                flash(f"Course {code} was updated.", "success")
                return redirect(url_for("admin.courses"))

    return render_template("admin/course_form.html", form=form, heading="Edit course")


@bp.post("/courses/<int:course_id>/toggle")
def course_toggle(course_id):
    course = db.get_or_404(Course, course_id)
    course.is_active = not course.is_active
    log_action("course.activate" if course.is_active else "course.deactivate", "course", course.id)
    db.session.commit()
    state = "activated" if course.is_active else "deactivated"
    flash(f"Course {course.code} was {state}.", "success")
    return redirect(url_for("admin.courses"))


# ---------- enrollments ----------

def _available_students(course_id):
    """Mahasiswa aktif yang belum terdaftar di course ini."""
    enrolled = db.select(Enrollment.student_id).where(Enrollment.course_id == course_id)
    stmt = (
        db.select(Student)
        .join(User, Student.user_id == User.id)
        .where(User.is_active.is_(True), Student.id.not_in(enrolled))
        .order_by(User.full_name)
    )
    students = db.session.scalars(stmt).all()
    return [(s.id, f"{s.user.full_name} ({s.student_number})") for s in students]


@bp.route("/courses/<int:course_id>/enrollments", methods=["GET", "POST"])
def course_enrollments(course_id):
    course = db.get_or_404(Course, course_id)

    if request.method == "POST" and not course.is_active:
        flash("Activate this course before enrolling students.", "warning")
        return redirect(url_for("admin.course_enrollments", course_id=course.id))

    form = EnrollmentForm()
    form.student_ids.choices = _available_students(course.id)

    if form.validate_on_submit():
        student_ids = sorted(set(form.student_ids.data))
        for student_id in student_ids:
            db.session.add(Enrollment(course_id=course.id, student_id=student_id))
        log_action("enrollment.add", "course", course.id, {"student_ids": student_ids})
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Some of the selected students are already enrolled. Please try again.", "danger")
        else:
            flash(f"{len(student_ids)} student(s) enrolled in {course.code}.", "success")
        return redirect(url_for("admin.course_enrollments", course_id=course.id))

    stmt = (
        db.select(Enrollment)
        .join(Student, Enrollment.student_id == Student.id)
        .join(User, Student.user_id == User.id)
        .where(Enrollment.course_id == course.id)
        .order_by(User.full_name)
    )
    rows = db.session.scalars(stmt).all()
    return render_template("admin/enrollments.html", course=course, form=form, rows=rows)


@bp.post("/courses/<int:course_id>/enrollments/<int:enrollment_id>/remove")
def enrollment_remove(course_id, enrollment_id):
    enrollment = db.get_or_404(Enrollment, enrollment_id)
    if enrollment.course_id != course_id:
        abort(404)
    name = enrollment.student.user.full_name
    log_action("enrollment.remove", "course", course_id, {"student_id": enrollment.student_id})
    db.session.delete(enrollment)
    db.session.commit()
    flash(f"{name} was removed from the course.", "success")
    return redirect(url_for("admin.course_enrollments", course_id=course_id))

# ---------- hapus data wajah mahasiswa ----------

@bp.route("/students/<int:profile_id>/face/delete", methods=["GET", "POST"])
def student_face_delete(profile_id):
    student = db.get_or_404(Student, profile_id)
    enrollment = db.session.scalar(
        db.select(FaceEnrollment).filter_by(student_id=student.id, status="active")
    )
    if enrollment is None:
        flash(f"{student.user.full_name} has no face data to delete.", "info")
        return redirect(url_for("admin.students"))

    form = DeleteFaceForm()
    if form.validate_on_submit():
        delete_face_enrollment(enrollment, deleted_by="admin")
        db.session.commit()
        flash(f"Face data of {student.user.full_name} was deleted.", "success")
        return redirect(url_for("admin.students"))

    return render_template(
        "admin/face_delete.html", form=form, student=student, sample_count=count_templates(enrollment.id)
    )