HOME_ENDPOINTS = {
    "admin": "main.admin_dashboard",
    "teacher": "main.teacher_dashboard",
    "student": "main.student_dashboard",
}


def home_endpoint_for(role):
    """Nama endpoint dashboard untuk sebuah role."""
    return HOME_ENDPOINTS.get(role, "auth.login")