from ..extensions import db


class Course(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    semester = db.Column(db.String(20), nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id", ondelete="RESTRICT"), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, server_default=db.text("true"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())

    teacher = db.relationship("Teacher")

    __table_args__ = (
        db.UniqueConstraint("code", "semester", name="uq_courses_code_semester"),
        db.Index("ix_courses_teacher_id", "teacher_id"),
    )


class Enrollment(db.Model):
    __tablename__ = "enrollments"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    enrolled_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())

    course = db.relationship("Course")
    student = db.relationship("Student")

    __table_args__ = (
        db.UniqueConstraint("course_id", "student_id", name="uq_enrollments_course_student"),
        db.Index("ix_enrollments_student_id", "student_id"),
    )