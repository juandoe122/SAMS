DANGEROUS_PREFIXES = ("=", "+", "-", "@")


def safe_cell(value):
    """Cegah CSV/formula injection.

    Sel teks yang diawali = + - @ (atau tab/CR/LF) bisa dijalankan sebagai rumus saat CSV dibuka di Excel.
    Sel seperti itu diberi awalan petik tunggal supaya dibaca sebagai teks biasa. Nilai selain teks tidak diubah.
    """
    if not isinstance(value, str) or not value:
        return value
    if value[0] in "\t\r\n" or value.lstrip()[:1] in DANGEROUS_PREFIXES:
        return "'" + value
    return value