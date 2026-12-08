"""Pencocokan wajah: membandingkan satu embedding dengan galeri template.

Metode yang dipakai (didokumentasikan sesuai syarat proyek):
- Kemiripan = cosine similarity antara dua vektor SFace 128 dimensi. Hasilnya
  sama dengan cv2.FaceRecognizerSF.match(..., FR_COSINE) di project FaceRecognition.
- Skor per orang = cosine TERTINGGI di antara semua template milik orang itu.
- Keputusan: kandidat terbaik diterima hanya kalau skornya >= threshold DAN
  selisihnya dengan kandidat kedua >= margin. Selain itu hasilnya "tidak dikenali"
  dan harus ditinjau manual. Sistem tidak pernah menebak.

DEFAULT_THRESHOLD dipinjam dari project lama dan BELUM diukur untuk SAMS.
Gunakan scripts/evaluate_matching.py untuk mengukurnya pada data uji berizin.
"""
from dataclasses import dataclass

import numpy as np

DEFAULT_THRESHOLD = 0.363
DEFAULT_MARGIN = 0.0


@dataclass(frozen=True)
class MatchResult:
    candidate_id: object  # kandidat terbaik; terisi walau ditolak, sebagai bahan tinjauan manual
    score: float | None
    second_score: float | None
    matched: bool
    reason: str  # match | no_templates | below_threshold | ambiguous


def _unit_rows(matrix):
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def cosine_similarity(a, b):
    """Cosine similarity antara dua vektor (tidak terpengaruh panjang vektor)."""
    return float(_unit_rows(a)[0] @ _unit_rows(b)[0])


def score_gallery(probe, gallery):
    """{id: skor tertinggi}. `gallery` berbentuk {id: array (jumlah_template, 128)}."""
    probe_unit = _unit_rows(probe)[0]
    scores = {}
    for person_id, templates in gallery.items():
        templates = np.asarray(templates)
        if templates.size == 0:
            continue
        scores[person_id] = float(np.max(_unit_rows(templates) @ probe_unit))
    return scores


def decide(scores, threshold=DEFAULT_THRESHOLD, margin=DEFAULT_MARGIN):
    """Ubah {id: skor} menjadi keputusan."""
    if not scores:
        return MatchResult(None, None, None, False, "no_templates")

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_id, best = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else None

    if best < threshold:
        return MatchResult(best_id, best, second, False, "below_threshold")
    if second is not None and best - second < margin:
        return MatchResult(best_id, best, second, False, "ambiguous")
    return MatchResult(best_id, best, second, True, "match")


def match_probe(probe, gallery, threshold=DEFAULT_THRESHOLD, margin=DEFAULT_MARGIN):
    return decide(score_gallery(probe, gallery), threshold, margin)




def classify(result, threshold, review_band):
    """Kelompokkan MatchResult menjadi tindakan absensi.

    match     : cukup yakin -> dicatat otomatis
    review    : skor tepat di bawah threshold (dalam `review_band`) -> instruktur yang memutuskan
    ambiguous : dua kandidat terlalu mirip -> tidak ditempelkan ke siapa pun
    unknown   : tidak dikenali -> hanya dihitung, tidak pernah ditempelkan ke mahasiswa
    """
    if result.reason == "match":
        return "match"
    if result.reason == "ambiguous":
        return "ambiguous"
    # Toleransi kecil 1e-9 supaya batas tepat tidak meleset karena pembulatan bilangan desimal.
    if (
        result.reason == "below_threshold"
        and result.score is not None
        and threshold - result.score <= review_band + 1e-9
    ):
        return "review"
    return "unknown"