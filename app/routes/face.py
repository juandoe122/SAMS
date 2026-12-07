from datetime import datetime, timedelta, timezone

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from ..extensions import db, login_manager
from ..face_recognition.service import MAX_IMAGE_BYTES, get_face_service
from ..forms.face import ConsentForm, DeleteFaceForm
from ..models import FaceEnrollment, FaceTemplate, Student
from ..services.face_data import count_templates, delete_face_enrollment
from ..utils.audit import log_action
from ..utils.consent import CONSENT_VERSION

bp = Blueprint("face", __name__, url_prefix="/student/face")

MIN_SAMPLES = 5
MAX_SAMPLES = 10
CONSENT_MAX_AGE = timedelta(minutes=30)


@bp.before_request
def require_student():
    """Berlaku untuk SEMUA route di blueprint ini: hanya mahasiswa yang sudah login."""
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != "student":
        abort(403)


# ---------- helper ----------

def _get_student():
    student = db.session.scalar(db.select(Student).filter_by(user_id=current_user.id))
    if student is None:
        abort(403)
    return student


def _active_enrollment(student_id):
    return db.session.scalar(db.select(FaceEnrollment).filter_by(student_id=student_id, status="active"))


def _valid_consent():
    """Waktu consent (UTC) kalau masih berlaku untuk sesi ini, selain itu None."""
    data = session.get("face_consent")
    if not isinstance(data, dict) or data.get("version") != CONSENT_VERSION:
        return None
    try:
        given_at = datetime.fromisoformat(data["at"])
    except (KeyError, TypeError, ValueError):
        return None
    if given_at.tzinfo is None:
        return None
    if datetime.now(timezone.utc) - given_at > CONSENT_MAX_AGE:
        return None
    return given_at


# ---------- halaman ----------

@bp.get("")
def status():
    student = _get_student()
    enrollment = _active_enrollment(student.id)
    sample_count = 0
    if enrollment is not None:
        sample_count = db.session.scalar(
            db.select(db.func.count(FaceTemplate.id)).where(FaceTemplate.enrollment_id == enrollment.id)
        )
    return render_template("student/face_status.html", enrollment=enrollment, sample_count=sample_count)


@bp.route("/consent", methods=["GET", "POST"])
def consent():
    student = _get_student()
    if _active_enrollment(student.id) is not None:
        flash("You already have a face enrollment.", "info")
        return redirect(url_for("face.status"))

    form = ConsentForm()
    if form.validate_on_submit():
        session["face_consent"] = {
            "version": CONSENT_VERSION,
            "at": datetime.now(timezone.utc).isoformat(),
        }
        return redirect(url_for("face.capture"))

    return render_template("student/face_consent.html", form=form, version=CONSENT_VERSION)


@bp.get("/capture")
def capture():
    student = _get_student()
    if _active_enrollment(student.id) is not None:
        flash("You already have a face enrollment.", "info")
        return redirect(url_for("face.status"))
    if _valid_consent() is None:
        flash("Please read and accept the consent information first.", "warning")
        return redirect(url_for("face.consent"))
    return render_template("student/face_capture.html", min_samples=MIN_SAMPLES, max_samples=MAX_SAMPLES)

@bp.route("/delete", methods=["GET", "POST"])
def delete_face():
    student = _get_student()
    enrollment = _active_enrollment(student.id)
    if enrollment is None:
        flash("You have no face data to delete.", "info")
        return redirect(url_for("face.status"))

    form = DeleteFaceForm()
    if form.validate_on_submit():
        delete_face_enrollment(enrollment, deleted_by="student")
        db.session.commit()
        session.pop("face_consent", None)
        flash("Your face data was deleted. You can enroll again at any time.", "success")
        return redirect(url_for("face.status"))

    return render_template("student/face_delete.html", form=form, sample_count=count_templates(enrollment.id))

# ---------- API untuk halaman capture ----------

@bp.post("/check")
def check():
    """Periksa satu frame. Tidak menyimpan apa pun."""
    student = _get_student()
    if _active_enrollment(student.id) is not None or _valid_consent() is None:
        return jsonify(status="error", message="Your session expired. Please reload the page."), 409

    upload = request.files.get("frame")
    if upload is None:
        return jsonify(status="error", message="No image was received."), 400

    data = upload.stream.read(MAX_IMAGE_BYTES + 1)
    try:
        result = get_face_service().extract_single(data)
    except Exception:
        current_app.logger.exception("Face check failed")
        return jsonify(status="error", message="Face processing failed. Please try again."), 500

    score = round(result.detection_score, 3) if result.detection_score is not None else None
    return jsonify(status=result.status, message=result.message, score=score, width=result.face_width)


@bp.post("/enroll")
def enroll():
    """Simpan enrollment. Semua frame diperiksa ULANG di server; klien tidak dipercaya."""
    student = _get_student()
    if _active_enrollment(student.id) is not None:
        return jsonify(ok=False, message="You already have a face enrollment."), 409

    consent_at = _valid_consent()
    if consent_at is None:
        return jsonify(ok=False, message="Your consent has expired. Please accept the consent information again."), 409

    uploads = request.files.getlist("frames")
    if not MIN_SAMPLES <= len(uploads) <= MAX_SAMPLES:
        return jsonify(ok=False, message=f"Send between {MIN_SAMPLES} and {MAX_SAMPLES} photos."), 400

    embeddings = []
    try:
        service = get_face_service()
        for upload in uploads:
            data = upload.stream.read(MAX_IMAGE_BYTES + 1)
            result = service.extract_single(data)
            if result.status == "ok":
                embeddings.append(result.embedding)
    except Exception:
        current_app.logger.exception("Face enrollment failed")
        return jsonify(ok=False, message="Face processing failed. Please try again."), 500

    if len(embeddings) < MIN_SAMPLES:
        return (
            jsonify(
                ok=False,
                message=f"Only {len(embeddings)} of {len(uploads)} photos were usable. "
                f"At least {MIN_SAMPLES} are required. Please start over.",
            ),
            422,
        )

    enrollment = FaceEnrollment(
        student_id=student.id,
        status="active",
        consent_given_at=consent_at,
        consent_text_version=CONSENT_VERSION,
        enrolled_by=current_user.id,
    )
    db.session.add(enrollment)
    db.session.flush()
    for embedding in embeddings:
        db.session.add(FaceTemplate(enrollment_id=enrollment.id, embedding=embedding))
    # Jangan pernah memasukkan data biometrik ke audit log.
    log_action("face.enroll", "student", student.id, {"samples": len(embeddings), "consent_version": CONSENT_VERSION})

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(ok=False, message="You already have a face enrollment."), 409

    session.pop("face_consent", None)
    flash("Your face enrollment is complete.", "success")
    return jsonify(ok=True, redirect=url_for("face.status"))