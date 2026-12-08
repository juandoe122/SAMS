from datetime import timedelta


def status_for_elapsed(elapsed, late_after_minutes):
    """'present' kalau tercatat dalam `late_after_minutes` menit pertama sejak sesi dimulai, selain itu 'late'."""
    return "present" if elapsed <= timedelta(minutes=late_after_minutes) else "late"