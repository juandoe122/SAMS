from flask_login import current_user

from ..extensions import db
from ..models import AuditLog


def log_action(action, target_type, target_id, details=None):
    """Tambahkan catatan audit ke sesi database saat ini.

    Dipanggil sebelum db.session.commit() supaya tersimpan satu transaksi
    dengan perubahan datanya. Jangan pernah menaruh password di `details`.
    """
    db.session.add(
        AuditLog(
            actor_user_id=current_user.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )
    )