from ..extensions import db


class FaceEnrollment(db.Model):
    __tablename__ = "face_enrollments"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    status = db.Column(db.String(10), nullable=False, server_default="active")
    consent_given_at = db.Column(db.DateTime(timezone=True), nullable=False)
    consent_text_version = db.Column(db.String(20), nullable=False)
    enrolled_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())
    deleted_at = db.Column(db.DateTime(timezone=True))

    student = db.relationship("Student")
    templates = db.relationship("FaceTemplate", back_populates="enrollment", passive_deletes=True)

    __table_args__ = (
        db.CheckConstraint("status IN ('active', 'deleted')", name="ck_face_enr_status"),
        db.CheckConstraint("(status = 'deleted') = (deleted_at IS NOT NULL)", name="ck_face_enr_deleted"),
        # Satu mahasiswa hanya boleh punya 1 enrollment wajah yang aktif
        db.Index(
            "uq_face_enr_one_active",
            "student_id",
            unique=True,
            postgresql_where=db.text("status = 'active'"),
        ),
    )


class FaceTemplate(db.Model):
    __tablename__ = "face_templates"

    id = db.Column(db.Integer, primary_key=True)
    enrollment_id = db.Column(
        db.Integer, db.ForeignKey("face_enrollments.id", ondelete="CASCADE"), nullable=False
    )
    embedding = db.Column(db.LargeBinary, nullable=False)
    model_name = db.Column(db.String(50), nullable=False, server_default="sface_2021dec")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())

    enrollment = db.relationship("FaceEnrollment", back_populates="templates")

    __table_args__ = (
        # SFace: 128 angka float32 x 4 byte = 512 byte
        db.CheckConstraint("octet_length(embedding) = 512", name="ck_templates_size"),
        db.Index("ix_templates_enrollment_id", "enrollment_id"),
    )