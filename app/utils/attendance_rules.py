from datetime import timedelta


def status_for_elapsed(elapsed, late_after_minutes):
    """'present' kalau tercatat dalam `late_after_minutes` menit pertama sejak sesi dimulai, selain itu 'late'."""
    return "present" if elapsed <= timedelta(minutes=late_after_minutes) else "late"


def attendance_rate(present, late, absent):
    """Persentase kehadiran sebagai pecahan 0..1, atau None kalau belum ada data.

    Rumus: (present + late) / (present + late + absent).
    'needs_review' belum dihitung karena keputusannya belum final.
    """
    total = present + late + absent
    return None if total == 0 else (present + late) / total


def week_start(today):
    """Tanggal Senin pada minggu yang sama dengan `today`."""
    return today - timedelta(days=today.weekday())