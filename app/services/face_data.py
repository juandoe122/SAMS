from datetime import datetime, timezone

from sqlalchemy import delete

from ..extensions import db
from ..models import FaceTemplate
from ..utils.audit import log_action


def count_templates(enrollment_id):
    return db.session.scalar(
        db.select(db.func.count(FaceTemplate.id)).where(FaceTemplate.enrollment_id == enrollment_id)
    )


def delete_face_enrollment(enrollment, deleted_by):
    """Hapus PERMANEN semua template wajah milik enrollment ini.

    Baris enrollment tidak dihapus, hanya ditandai 'deleted', sebagai catatan
    consent dan penghapusan (berisi tanggal saja, tanpa data wajah).
    Commit dilakukan oleh pemanggil.
    """
    result = db.session.execute(delete(FaceTemplate).where(FaceTemplate.enrollment_id == enrollment.id))
    enrollment.status = "deleted"
    enrollment.deleted_at = datetime.now(timezone.utc)
    log_action(
        "face.delete",
        "student",
        enrollment.student_id,
        {"deleted_by": deleted_by, "templates_deleted": result.rowcount},
    )
    return result.rowcount