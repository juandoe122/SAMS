"""Deteksi wajah (YuNet) dan ekstraksi fitur wajah (SFace) untuk SAMS.

Semua nilai ambang di file ini adalah nilai AWAL yang belum diukur pada data
nyata. Nilai-nilai ini akan diuji dan disesuaikan di Phase 6.
"""
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MODELS_DIR = Path(__file__).resolve().parent / "models"
DETECTOR_MODEL = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
RECOGNIZER_MODEL = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

# Parameter detector YuNet (sama dengan project FaceRecognition sebelumnya).
DETECTION_SCORE_THRESHOLD = 0.7
NMS_THRESHOLD = 0.3
TOP_K = 5000

# Syarat kualitas khusus untuk ENROLLMENT (nilai awal, belum diukur).
def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


MIN_ENROLL_SCORE = _env_float("FACE_MIN_ENROLL_SCORE", 0.9)
MIN_ENROLL_FACE_SIZE = 80  # piksel, sisi terpendek kotak wajah

# Batas keamanan untuk gambar yang diterima dari pengguna.
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_SIDE = 1280

EMBEDDING_DIM = 128
EMBEDDING_BYTES = EMBEDDING_DIM * 4  # 128 angka float32 x 4 byte = 512 byte


@dataclass(frozen=True)
class ExtractionResult:
    status: str  # ok | invalid_image | no_face | multiple_faces | face_too_small | low_confidence
    message: str
    embedding: bytes | None = None
    detection_score: float | None = None
    face_width: int | None = None


MESSAGES = {
    "ok": "Face captured.",
    "invalid_image": "The image could not be read. Please try again.",
    "no_face": "No face was detected. Face the camera in good lighting.",
    "multiple_faces": "More than one face was detected. Only one person should be in the frame.",
    "face_too_small": "Your face is too small in the frame. Move closer to the camera.",
    "low_confidence": "The face was not clear enough. Improve the lighting and face the camera directly.",
}


def decode_image(data):
    """Ubah bytes gambar (JPEG/PNG) jadi array OpenCV. Mengembalikan None kalau tidak valid."""
    if not isinstance(data, (bytes, bytearray)) or not data or len(data) > MAX_IMAGE_BYTES:
        return None
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest > MAX_IMAGE_SIDE:
        scale = MAX_IMAGE_SIDE / longest
        image = cv2.resize(image, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)
    return image


def embedding_to_bytes(vector):
    """Vektor SFace (128 float32) -> 512 byte untuk disimpan di database."""
    array = np.asarray(vector, dtype=np.float32).reshape(-1)
    if array.shape != (EMBEDDING_DIM,) or not np.all(np.isfinite(array)):
        raise ValueError("Invalid face embedding.")
    return array.astype("<f4").tobytes()


def bytes_to_embedding(data):
    """512 byte dari database -> vektor float32 berisi 128 angka."""
    if len(data) != EMBEDDING_BYTES:
        raise ValueError("Invalid stored embedding size.")
    array = np.frombuffer(data, dtype="<f4").astype(np.float32)
    if not np.all(np.isfinite(array)):
        raise ValueError("Invalid stored embedding values.")
    return array


class FaceService:
    def __init__(self, detector_path=DETECTOR_MODEL, recognizer_path=RECOGNIZER_MODEL):
        for path in (detector_path, recognizer_path):
            if not Path(path).is_file():
                raise FileNotFoundError(f"Face model file not found: {path}")
        self._detector = cv2.FaceDetectorYN.create(
            str(detector_path), "", (320, 320), DETECTION_SCORE_THRESHOLD, NMS_THRESHOLD, TOP_K
        )
        self._recognizer = cv2.FaceRecognizerSF.create(str(recognizer_path), "")
        # Objek OpenCV tidak aman dipakai bersamaan dari banyak thread.
        self._lock = threading.Lock()

    def detect(self, image):
        """Semua wajah pada gambar (array Nx15; kolom terakhir = skor). Kosong kalau tidak ada."""
        height, width = image.shape[:2]
        with self._lock:
            self._detector.setInputSize((width, height))
            _, faces = self._detector.detect(image)
        if faces is None:
            return np.empty((0, 15), dtype=np.float32)
        return faces

    def embed(self, image, face):
        """Fitur SFace (128 float32) dari satu wajah hasil detect()."""
        with self._lock:
            aligned = self._recognizer.alignCrop(image, face)
            feature = self._recognizer.feature(aligned)
        vector = np.asarray(feature, dtype=np.float32).reshape(-1)
        if vector.shape != (EMBEDDING_DIM,) or not np.all(np.isfinite(vector)):
            raise ValueError("The recognizer returned an invalid feature vector.")
        return vector

    def extract_single(self, data):
        """Untuk enrollment: gambar harus berisi tepat satu wajah yang cukup jelas."""
        image = decode_image(data)
        if image is None:
            return ExtractionResult("invalid_image", MESSAGES["invalid_image"])

        faces = self.detect(image)
        if len(faces) == 0:
            return ExtractionResult("no_face", MESSAGES["no_face"])
        if len(faces) > 1:
            return ExtractionResult("multiple_faces", MESSAGES["multiple_faces"])

        face = faces[0]
        score = float(face[14])
        width = int(min(face[2], face[3]))

        if width < MIN_ENROLL_FACE_SIZE:
            return ExtractionResult(
                "face_too_small", MESSAGES["face_too_small"], detection_score=score, face_width=width
            )
        if score < MIN_ENROLL_SCORE:
            return ExtractionResult(
                "low_confidence", MESSAGES["low_confidence"], detection_score=score, face_width=width
            )

        embedding = embedding_to_bytes(self.embed(image, face))
        return ExtractionResult(
            "ok", MESSAGES["ok"], embedding=embedding, detection_score=score, face_width=width
        )


_service = None
_service_lock = threading.Lock()


def get_face_service():
    """Model dimuat sekali saja (lazy), lalu dipakai ulang oleh semua request."""
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = FaceService()
    return _service