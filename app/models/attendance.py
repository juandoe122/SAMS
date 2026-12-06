from ..extensions import db


class AttendanceSession(db.Model):
    __tablename__ = "attendance_sessions"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id", ondelete="RESTRICT"), nullable=False)
    session_date = db.Column(db.Date, nullable=False, server_default=db.text("CURRENT_DATE"))
    started_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())
    ended_at = db.Column(db.DateTime(timezone=True))
    status = db.Column(db.String(10), nullable=False, server_default="open")
    late_after_minutes = db.Column(db.Integer, nullable=False, server_default="15")

    course = db.relationship("Course")
    teacher = db.relationship("Teacher")

    __table_args__ = (
        db.CheckConstraint("status IN ('open', 'closed')", name="ck_sessions_status"),
        db.CheckConstraint("late_after_minutes >= 0", name="ck_sessions_late"),
        db.CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_sessions_time"),
        db.CheckConstraint("(status = 'closed') = (ended_at IS NOT NULL)", name="ck_sessions_closed"),
        db.Index("ix_sessions_course_date", "course_id", "session_date"),
        # Satu course hanya boleh punya 1 sesi yang sedang terbuka
        db.Index(
            "uq_sessions_one_open_per_course",
            "course_id",
            unique=True,
            postgresql_where=db.text("status = 'open'"),
        ),
    )


class AttendanceRecord(db.Model):
    __tablename__ = "attendance_records"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("attendance_sessions.id", ondelete="RESTRICT"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    status = db.Column(db.String(12), nullable=False)
    method = db.Column(db.String(10), nullable=False)
    recorded_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())
    match_score = db.Column(db.Numeric(5, 4))
    note = db.Column(db.Text)
    updated_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now(), onupdate=db.func.now()
    )

    session = db.relationship("AttendanceSession")
    student = db.relationship("Student")

    __table_args__ = (
        db.UniqueConstraint("session_id", "student_id", name="uq_records_session_student"),
        db.CheckConstraint("status IN ('present', 'late', 'absent', 'needs_review')", name="ck_records_status"),
        db.CheckConstraint("method IN ('face', 'manual', 'system')", name="ck_records_method"),
        db.CheckConstraint(
            "match_score IS NULL OR (match_score >= -1 AND match_score <= 1)", name="ck_records_score"
        ),
        db.CheckConstraint("method <> 'face' OR match_score IS NOT NULL", name="ck_records_face_score"),
        db.Index("ix_records_student_id", "student_id"),
    )