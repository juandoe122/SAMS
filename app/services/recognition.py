"""Pengenalan wajah untuk satu frame kamera di dalam sesi absensi.

Aturan penting:
- Hanya dibandingkan dengan mahasiswa AKTIF yang terdaftar di course sesi ini
  dan punya enrollment wajah aktif.
- Wajah yang tidak dikenali TIDAK PERNAH ditempelkan ke mahasiswa mana pun.
- Catatan yang sudah ada tidak pernah ditimpa (termasuk koreksi manual instruktur).
  Satu-satunya perubahan otomatis: 'needs_review' dari wajah dinaikkan jadi
  present/late kalau kemudian ada kecocokan yang yakin.
- Tidak ada gambar yang disimpan. Frame hanya diproses di memori.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np
from flask import current_app
from sqlalchemy import and_, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..extensions import db
from ..face_recognition.matcher import classify, decide, score_gallery
from ..face_recognition.service import bytes_to_embedding, decode_image, get_face_service
from ..models import AttendanceRecord, Enrollment, FaceEnrollment, FaceTemplate, Student, User
from ..utils.attendance_rules import status_for_elapsed
from ..utils.audit import log_action

MAX_FACES_PER_FRAME = 10
MIN_PROBE_FACE_SIZE = 60  # piksel, sisi terpendek kotak wajah. Nilai awal, belum diukur.


@dataclass
class FaceOutcome:
    kind: str  # recorded | upgraded | already | review | unknown | ambiguous | too_small
    name: str | None = None
    status: str | None = None
    score: float | None = None


@dataclass
class FrameResult:
    outcomes: list = field(default_factory=list)
    changed: bool = False
    gallery_students: int = 0
    skipped_faces: int = 0
    invalid_image: bool = False


def load_gallery(course_id):
    """({student_id: array template}, {student_id: nama}) untuk mahasiswa aktif course ini."""
    rows = db.session.execute(
        db.select(Student.id, User.full_name, FaceTemplate.embedding)
        .select_from(Enrollment)
        .join(Student, Enrollment.student_id == Student.id)
        .join(User, Student.user_id == User.id)
        .join(
            FaceEnrollment,
            and_(FaceEnrollment.student_id == Student.id, FaceEnrollment.status == "active"),
        )
        .join(FaceTemplate, FaceTemplate.enrollment_id == FaceEnrollment.id)
        .where(Enrollment.course_id == course_id, User.is_active.is_(True))
    ).all()

    vectors, names = {}, {}
    for student_id, full_name, embedding in rows:
        try:
            vector = bytes_to_embedding(bytes(embedding))
        except ValueError:
            current_app.logger.warning("Skipping an invalid stored template (student id %s)", student_id)
            continue
        vectors.setdefault(student_id, []).append(vector)
        names[student_id] = full_name
    return {sid: np.stack(items) for sid, items in vectors.items()}, names


def _insert_record(session_id, student_id, status, score):
    """True kalau baris baru dibuat. Atomik di database: kalau sudah ada, tidak terjadi apa-apa."""
    stmt = (
        pg_insert(AttendanceRecord)
        .values(
            session_id=session_id,
            student_id=student_id,
            status=status,
            method="face",
            match_score=round(float(score), 4),
        )
        .on_conflict_do_nothing(constraint="uq_records_session_student")
        .returning(AttendanceRecord.id)
    )
    return db.session.execute(stmt).scalar_one_or_none() is not None


def _upgrade_review(session_id, student_id, status, score):
    """Naikkan 'needs_review' dari wajah menjadi present/late. Catatan lain tidak disentuh."""
    stmt = (
        update(AttendanceRecord)
        .where(
            AttendanceRecord.session_id == session_id,
            AttendanceRecord.student_id == student_id,
            AttendanceRecord.status == "needs_review",
            AttendanceRecord.method == "face",
        )
        .values(status=status, match_score=round(float(score), 4), recorded_at=func.now(), updated_at=func.now())
        .returning(AttendanceRecord.id)
        .execution_options(synchronize_session=False)
    )
    return db.session.execute(stmt).scalar_one_or_none() is not None


def recognize_frame(attendance_session, data):
    """Proses satu frame. Pemanggil bertanggung jawab atas rollback kalau terjadi exception."""
    result = FrameResult()

    image = decode_image(data)
    if image is None:
        result.invalid_image = True
        return result

    gallery, names = load_gallery(attendance_session.course_id)
    result.gallery_students = len(gallery)
    if not gallery:
        return result

    service = get_face_service()
    faces = service.detect(image)
    if len(faces) == 0:
        return result

    # Wajah terbesar dulu; jumlah yang diproses per frame dibatasi.
    order = sorted(range(len(faces)), key=lambda i: float(faces[i][2]) * float(faces[i][3]), reverse=True)
    result.skipped_faces = max(0, len(order) - MAX_FACES_PER_FRAME)

    config = current_app.config
    threshold = config["FACE_MATCH_THRESHOLD"]
    margin = config["FACE_MATCH_MARGIN"]
    band = config["FACE_REVIEW_BAND"]
    status_now = status_for_elapsed(
        datetime.now(timezone.utc) - attendance_session.started_at, attendance_session.late_after_minutes
    )

    for index in order[:MAX_FACES_PER_FRAME]:
        face = faces[index]
        if min(float(face[2]), float(face[3])) < MIN_PROBE_FACE_SIZE:
            result.outcomes.append(FaceOutcome("too_small"))
            continue

        match = decide(score_gallery(service.embed(image, face), gallery), threshold, margin)
        kind = classify(match, threshold, band)
        score = match.score

        if kind == "match":
            student_id = match.candidate_id
            name = names[student_id]
            if _insert_record(attendance_session.id, student_id, status_now, score):
                outcome_kind = "recorded"
            elif _upgrade_review(attendance_session.id, student_id, status_now, score):
                outcome_kind = "upgraded"
            else:
                outcome_kind = "already"
            result.outcomes.append(FaceOutcome(outcome_kind, name, status_now, score))
            if outcome_kind != "already":
                result.changed = True
                log_action(
                    "attendance.face",
                    "attendance_session",
                    attendance_session.id,
                    {"student_id": student_id, "status": status_now, "kind": outcome_kind, "score": round(score, 3)},
                )

        elif kind == "review":
            student_id = match.candidate_id
            name = names[student_id]
            if _insert_record(attendance_session.id, student_id, "needs_review", score):
                result.outcomes.append(FaceOutcome("review", name, "needs_review", score))
                result.changed = True
                log_action(
                    "attendance.face",
                    "attendance_session",
                    attendance_session.id,
                    {"student_id": student_id, "status": "needs_review", "kind": "review", "score": round(score, 3)},
                )
            else:
                result.outcomes.append(FaceOutcome("already", name, None, score))

        else:  # ambiguous atau unknown: tanpa nama
            result.outcomes.append(FaceOutcome(kind, score=score))

    db.session.commit()
    return result