"""Uji modul wajah dengan satu file gambar.

Jalankan dari root repo:  python -m scripts.test_face_service tmp\\foto.jpg
Jangan commit foto wajah. Simpan di folder tmp/ (sudah di-ignore Git).
"""
import sys
import time
from pathlib import Path

from app.face_recognition.service import EMBEDDING_BYTES, get_face_service


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m scripts.test_face_service <image_path>")
    path = Path(sys.argv[1])
    if not path.is_file():
        sys.exit(f"File not found: {path}")

    data = path.read_bytes()
    service = get_face_service()

    start = time.perf_counter()
    result = service.extract_single(data)
    elapsed_ms = (time.perf_counter() - start) * 1000

    print("status          :", result.status)
    print("message         :", result.message)
    print("detection score :", result.detection_score)
    print("face width (px) :", result.face_width)
    print(f"time            : {elapsed_ms:.0f} ms")

    if result.embedding is not None:
        print("embedding bytes :", len(result.embedding), f"(expected {EMBEDDING_BYTES})")
        repeat = service.extract_single(data)
        print("same on repeat  :", repeat.embedding == result.embedding)


if __name__ == "__main__":
    main()