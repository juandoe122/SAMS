"""Seed akun dan data DEMO. Aman dijalankan berulang (idempotent).

Jalankan dari root repo:  python -m scripts.seed
Password semua akun demo dibaca dari DEMO_PASSWORD di file .env.
"""
import os
import sys

from app import create_app
from app.extensions import db
from app.models import Course, Enrollment, Student, Teacher, User


def get_or_create_user(email, full_name, role, password):
    user = db.session.scalar(db.select(User).filter_by(email=email))
    if user is not None:
        return user, False
    user = User(email=email, full_name=full_name, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    return user, True


def main():
    password = os.environ.get("DEMO_PASSWORD")
    if not password or len(password) < 8:
        sys.exit("DEMO_PASSWORD di file .env harus diisi (minimal 8 karakter).")

    app = create_app()
    with app.app_context():
        try:
            created = []

            admin, new = get_or_create_user("admin@sams.local", "Demo Admin", "admin", password)
            if new:
                created.append("admin@sams.local")

            teacher_user, new = get_or_create_user("teacher1@sams.local", "Demo Teacher 1", "teacher", password)
            if new:
                created.append("teacher1@sams.local")
            teacher = db.session.scalar(db.select(Teacher).filter_by(user_id=teacher_user.id))
            if teacher is None:
                teacher = Teacher(user_id=teacher_user.id, teacher_number="DEMO-T001")
                db.session.add(teacher)
                db.session.flush()

            students = []
            for i in range(1, 4):
                email = f"student{i}@sams.local"
                user, new = get_or_create_user(email, f"Demo Student {i}", "student", password)
                if new:
                    created.append(email)
                student = db.session.scalar(db.select(Student).filter_by(user_id=user.id))
                if student is None:
                    student = Student(user_id=user.id, student_number=f"DEMO-S{i:03d}")
                    db.session.add(student)
                    db.session.flush()
                students.append(student)

            course = db.session.scalar(db.select(Course).filter_by(code="DEMO101", semester="DEMO-2026"))
            if course is None:
                course = Course(code="DEMO101", name="Demo Course", semester="DEMO-2026", teacher_id=teacher.id)
                db.session.add(course)
                db.session.flush()
                created.append("course DEMO101")

            for student in students:
                exists = db.session.scalar(
                    db.select(Enrollment).filter_by(course_id=course.id, student_id=student.id)
                )
                if exists is None:
                    db.session.add(Enrollment(course_id=course.id, student_id=student.id))

            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

    if created:
        print("Dibuat:", ", ".join(created))
    else:
        print("Tidak ada yang dibuat (data demo sudah ada).")


if __name__ == "__main__":
    main()