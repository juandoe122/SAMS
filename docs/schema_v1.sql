BEGIN;

-- ===== Akun =====
CREATE TABLE users (
    id            SERIAL PRIMARY KEY,
    email         VARCHAR(255) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name     VARCHAR(150) NOT NULL,
    role          VARCHAR(10)  NOT NULL,
    is_active     BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_users_email UNIQUE (email),
    CONSTRAINT ck_users_email_lower CHECK (email = lower(email)),
    CONSTRAINT ck_users_role CHECK (role IN ('admin', 'teacher', 'student'))
);
CREATE INDEX ix_users_role ON users (role);

CREATE TABLE students (
    id             SERIAL PRIMARY KEY,
    user_id        INTEGER     NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    student_number VARCHAR(30) NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_students_user   UNIQUE (user_id),
    CONSTRAINT uq_students_number UNIQUE (student_number)
);

CREATE TABLE teachers (
    id             SERIAL PRIMARY KEY,
    user_id        INTEGER     NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    teacher_number VARCHAR(30) NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_teachers_user   UNIQUE (user_id),
    CONSTRAINT uq_teachers_number UNIQUE (teacher_number)
);

-- ===== Mata kuliah & pendaftaran =====
CREATE TABLE courses (
    id         SERIAL PRIMARY KEY,
    code       VARCHAR(20)  NOT NULL,
    name       VARCHAR(150) NOT NULL,
    semester   VARCHAR(20)  NOT NULL,
    teacher_id INTEGER      NOT NULL REFERENCES teachers (id) ON DELETE RESTRICT,
    is_active  BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_courses_code_semester UNIQUE (code, semester)
);
CREATE INDEX ix_courses_teacher_id ON courses (teacher_id);

CREATE TABLE enrollments (
    id          SERIAL PRIMARY KEY,
    course_id   INTEGER     NOT NULL REFERENCES courses (id)  ON DELETE RESTRICT,
    student_id  INTEGER     NOT NULL REFERENCES students (id) ON DELETE RESTRICT,
    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_enrollments_course_student UNIQUE (course_id, student_id)
);
CREATE INDEX ix_enrollments_student_id ON enrollments (student_id);

-- ===== Sesi & catatan absensi =====
CREATE TABLE attendance_sessions (
    id                 SERIAL PRIMARY KEY,
    course_id          INTEGER     NOT NULL REFERENCES courses (id)  ON DELETE RESTRICT,
    teacher_id         INTEGER     NOT NULL REFERENCES teachers (id) ON DELETE RESTRICT,
    session_date       DATE        NOT NULL DEFAULT CURRENT_DATE,
    started_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at           TIMESTAMPTZ,
    status             VARCHAR(10) NOT NULL DEFAULT 'open',
    late_after_minutes INTEGER     NOT NULL DEFAULT 15,
    CONSTRAINT ck_sessions_status CHECK (status IN ('open', 'closed')),
    CONSTRAINT ck_sessions_late   CHECK (late_after_minutes >= 0),
    CONSTRAINT ck_sessions_time   CHECK (ended_at IS NULL OR ended_at >= started_at),
    CONSTRAINT ck_sessions_closed CHECK ((status = 'closed') = (ended_at IS NOT NULL))
);
CREATE INDEX ix_sessions_course_date ON attendance_sessions (course_id, session_date);
-- Satu course hanya boleh punya 1 sesi yang sedang terbuka
CREATE UNIQUE INDEX uq_sessions_one_open_per_course
    ON attendance_sessions (course_id) WHERE status = 'open';

CREATE TABLE attendance_records (
    id          SERIAL PRIMARY KEY,
    session_id  INTEGER      NOT NULL REFERENCES attendance_sessions (id) ON DELETE RESTRICT,
    student_id  INTEGER      NOT NULL REFERENCES students (id)            ON DELETE RESTRICT,
    status      VARCHAR(12)  NOT NULL,
    method      VARCHAR(10)  NOT NULL,
    recorded_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
    match_score NUMERIC(5,4),
    note        TEXT,
    updated_by  INTEGER REFERENCES users (id) ON DELETE SET NULL,
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_records_session_student UNIQUE (session_id, student_id),
    CONSTRAINT ck_records_status CHECK (status IN ('present', 'late', 'absent', 'needs_review')),
    CONSTRAINT ck_records_method CHECK (method IN ('face', 'manual', 'system')),
    CONSTRAINT ck_records_score  CHECK (match_score IS NULL OR (match_score >= -1 AND match_score <= 1)),
    CONSTRAINT ck_records_face_score CHECK (method <> 'face' OR match_score IS NOT NULL)
);
CREATE INDEX ix_records_student_id ON attendance_records (student_id);

-- ===== Wajah: consent + template =====
CREATE TABLE face_enrollments (
    id                   SERIAL PRIMARY KEY,
    student_id           INTEGER     NOT NULL REFERENCES students (id) ON DELETE RESTRICT,
    status               VARCHAR(10) NOT NULL DEFAULT 'active',
    consent_given_at     TIMESTAMPTZ NOT NULL,
    consent_text_version VARCHAR(20) NOT NULL,
    enrolled_by          INTEGER REFERENCES users (id) ON DELETE SET NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at           TIMESTAMPTZ,
    CONSTRAINT ck_face_enr_status  CHECK (status IN ('active', 'deleted')),
    CONSTRAINT ck_face_enr_deleted CHECK ((status = 'deleted') = (deleted_at IS NOT NULL))
);
-- Satu mahasiswa hanya boleh punya 1 enrollment wajah yang aktif
CREATE UNIQUE INDEX uq_face_enr_one_active
    ON face_enrollments (student_id) WHERE status = 'active';

CREATE TABLE face_templates (
    id            SERIAL PRIMARY KEY,
    enrollment_id INTEGER     NOT NULL REFERENCES face_enrollments (id) ON DELETE CASCADE,
    embedding     BYTEA       NOT NULL,
    model_name    VARCHAR(50) NOT NULL DEFAULT 'sface_2021dec',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- SFace: 128 angka float32 x 4 byte = 512 byte
    CONSTRAINT ck_templates_size CHECK (octet_length(embedding) = 512)
);
CREATE INDEX ix_templates_enrollment_id ON face_templates (enrollment_id);

-- ===== Audit =====
CREATE TABLE audit_logs (
    id            BIGSERIAL PRIMARY KEY,
    actor_user_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
    action        VARCHAR(50) NOT NULL,
    target_type   VARCHAR(50),
    target_id     INTEGER,
    details       JSONB,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_created_at ON audit_logs (created_at);
CREATE INDEX ix_audit_actor      ON audit_logs (actor_user_id);

COMMIT;