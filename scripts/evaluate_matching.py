"""Ukur kinerja pencocokan wajah pada dataset uji yang SUDAH ADA PERSETUJUANNYA.

Struktur folder (satu sub-folder per orang, nama folder pakai kode, bukan nama asli):

    tmp\\eval\\
        P01\\*.jpg         orang yang di-enroll
        P02\\*.jpg
        stranger_S01\\*.jpg   orang yang TIDAK di-enroll (untuk mengukur salah terima)

Cara kerja:
- Untuk tiap orang yang di-enroll, N foto pertama yang lolos syarat enrollment
  menjadi template. Foto sisanya menjadi foto uji (probe).
- Semua foto orang "stranger_" menjadi probe dari orang yang tidak dikenal.
- Tidak ada gambar atau embedding yang disimpan. File CSV hanya berisi skor.

Jalankan dari root repo:
    python -m scripts.evaluate_matching tmp\\eval --enroll 5
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from app.face_recognition.matcher import DEFAULT_MARGIN, DEFAULT_THRESHOLD, decide, score_gallery
from app.face_recognition.service import MAX_IMAGE_BYTES, bytes_to_embedding, decode_image, get_face_service

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
STRANGER_PREFIX = "stranger_"


# ---------- bagian perhitungan (tidak menyentuh gambar, bisa diuji sendiri) ----------

def evaluate(gallery, probes, thresholds, margin):
    """gallery: {orang: array (n, 128)}.
    probes: list (label, embedding); label None = orang yang tidak di-enroll (stranger).
    """
    rows = []
    genuine, impostor = [], []
    for label, embedding in probes:
        scores = score_gallery(embedding, gallery)
        rows.append((label, scores))
        for person, score in scores.items():
            if label is not None and person == label:
                genuine.append(score)
            else:
                impostor.append(score)

    enrolled_rows = [(label, scores) for label, scores in rows if label is not None]
    stranger_rows = [(label, scores) for label, scores in rows if label is None]

    table = []
    for t in thresholds:
        correct = false_match = missed = 0
        for label, scores in enrolled_rows:
            result = decide(scores, t, margin)
            if not result.matched:
                missed += 1
            elif result.candidate_id == label:
                correct += 1
            else:
                false_match += 1
        stranger_accepted = sum(1 for _, scores in stranger_rows if decide(scores, t, margin).matched)
        n_enrolled = len(enrolled_rows)
        n_strangers = len(stranger_rows)
        table.append(
            {
                "threshold": t,
                "frr": float(np.mean(np.array(genuine) < t)) if genuine else None,
                "far": float(np.mean(np.array(impostor) >= t)) if impostor else None,
                "correct": correct / n_enrolled if n_enrolled else None,
                "false_match": false_match / n_enrolled if n_enrolled else None,
                "missed": missed / n_enrolled if n_enrolled else None,
                "stranger_accept": stranger_accepted / n_strangers if n_strangers else None,
            }
        )
    return {
        "rows": rows,
        "genuine": genuine,
        "impostor": impostor,
        "n_enrolled_probes": len(enrolled_rows),
        "n_stranger_probes": len(stranger_rows),
        "table": table,
    }


def _pct(value):
    return "    -" if value is None else f"{value * 100:5.1f}%"


def _stats(values):
    if not values:
        return "-"
    return f"min {min(values):.3f} / mean {sum(values) / len(values):.3f} / max {max(values):.3f}"


def print_report(result, margin):
    print()
    print(f"genuine comparisons  : {len(result['genuine'])}  ({_stats(result['genuine'])})")
    print(f"impostor comparisons : {len(result['impostor'])}  ({_stats(result['impostor'])})")
    print(f"probes of enrolled people: {result['n_enrolled_probes']}   probes of strangers: {result['n_stranger_probes']}")
    print(f"margin: {margin}")
    print()
    header = f"{'threshold':>9} | {'FRR':>6} {'FAR':>6} | {'correct':>7} {'false-match':>11} {'missed':>7} | {'stranger-accepted':>17}"
    print(header)
    print("-" * len(header))
    for row in result["table"]:
        mark = "  <- project default" if abs(row["threshold"] - DEFAULT_THRESHOLD) < 1e-9 else ""
        print(
            f"{row['threshold']:>9.3f} | {_pct(row['frr']):>6} {_pct(row['far']):>6} | "
            f"{_pct(row['correct']):>7} {_pct(row['false_match']):>11} {_pct(row['missed']):>7} | "
            f"{_pct(row['stranger_accept']):>17}{mark}"
        )
    print()
    print("FRR = genuine comparisons rejected. FAR = impostor comparisons accepted (1:1 view).")
    print("correct / false-match / missed = what happens to probes of enrolled people when matched against everyone (1:N view).")
    print("stranger-accepted = probes of people who are NOT enrolled that were wrongly matched to someone.")
    n_imp = len(result["impostor"])
    if n_imp:
        print(
            f"Note: 0 observed errors does not mean a 0% true error rate. With {n_imp} impostor comparisons, "
            f"the 95% upper bound for FAR is roughly {300 / n_imp:.1f}% when none were observed."
        )


# ---------- bagian pemuatan gambar ----------

def _image_files(folder):
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
    return sorted(files, key=lambda p: p.name.lower())


def _probe_embedding(service, data):
    """Untuk absensi nyata: wajah dideteksi dengan batas detector biasa, tidak seketat enrollment."""
    image = decode_image(data)
    if image is None:
        return None, "invalid_image"
    faces = service.detect(image)
    if len(faces) == 0:
        return None, "no_face"
    if len(faces) > 1:
        return None, "multiple_faces"
    return service.embed(image, faces[0]), "ok"


def load_dataset(root, enroll_n):
    service = get_face_service()
    gallery, probes = {}, []
    stats = Counter()
    enroll_scores = []

    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        is_stranger = folder.name.lower().startswith(STRANGER_PREFIX)
        templates, person_probes = [], []

        for path in _image_files(folder):
            if path.stat().st_size > MAX_IMAGE_BYTES:
                stats["too_large"] += 1
                continue
            data = path.read_bytes()

            if not is_stranger and len(templates) < enroll_n:
                result = service.extract_single(data)
                stats[f"enroll_{result.status}"] += 1
                if result.detection_score is not None:
                    enroll_scores.append(result.detection_score)
                if result.status == "ok":
                    templates.append(bytes_to_embedding(result.embedding))
                continue

            embedding, reason = _probe_embedding(service, data)
            stats[f"probe_{reason}"] += 1
            if embedding is not None:
                person_probes.append(embedding)

        if is_stranger:
            probes.extend((None, e) for e in person_probes)
            stats["stranger_people"] += 1
        elif len(templates) < enroll_n or not person_probes:
            print(
                f"WARNING: {folder.name}: {len(templates)} usable enrollment photos and {len(person_probes)} usable probes "
                f"(need {enroll_n} and at least 1). Skipped.",
                file=sys.stderr,
            )
        else:
            gallery[folder.name] = np.stack(templates)
            probes.extend((folder.name, e) for e in person_probes)
            stats["enrolled_people"] += 1

    return gallery, probes, stats, enroll_scores


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", help="folder dataset uji (satu sub-folder per orang)")
    parser.add_argument("--enroll", type=int, default=5, help="jumlah foto template per orang (default 5)")
    parser.add_argument("--margin", type=float, default=DEFAULT_MARGIN, help="selisih minimum kandidat 1 dan 2")
    parser.add_argument("--out", default="tmp/matching_scores.csv", help="CSV skor per probe (tanpa gambar/embedding)")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        sys.exit(f"Folder not found: {root}")
    if args.enroll < 1:
        sys.exit("--enroll must be at least 1")

    gallery, probes, stats, enroll_scores = load_dataset(root, args.enroll)

    print("Dataset summary")
    print(f"  enrolled people : {stats['enrolled_people']}")
    print(f"  stranger people : {stats['stranger_people']}")
    for key in sorted(k for k in stats if k.startswith("enroll_")):
        print(f"  {key:<28}: {stats[key]}")
    for key in sorted(k for k in stats if k.startswith("probe_")):
        print(f"  {key:<28}: {stats[key]}")
    if stats["too_large"]:
        print(f"  skipped (file > 5 MB)       : {stats['too_large']}")
    if enroll_scores:
        print(f"  enrollment detection scores : {_stats(enroll_scores)}")

    if len(gallery) < 2:
        sys.exit("Need at least 2 enrolled people with enough usable photos to measure false matches.")

    low, high = 0.20, 0.75
    thresholds = sorted({round(float(t), 3) for t in np.arange(low, high + 1e-9, 0.05)} | {DEFAULT_THRESHOLD})
    result = evaluate(gallery, probes, thresholds, args.margin)
    print_report(result, args.margin)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["probe_person", "kind", "best_candidate", "best_score", "second_score", "own_score"])
        for label, scores in result["rows"]:
            ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
            best_id, best = ranked[0]
            second = ranked[1][1] if len(ranked) > 1 else ""
            own = scores.get(label, "") if label is not None else ""
            writer.writerow([label or "(stranger)", "enrolled" if label else "stranger", best_id, f"{best:.4f}",
                             f"{second:.4f}" if second != "" else "", f"{own:.4f}" if own != "" else ""])
    print(f"Per-probe scores written to: {out}")


if __name__ == "__main__":
    main()