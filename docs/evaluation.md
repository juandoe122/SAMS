# Face recognition evaluation

## Status: NOT EVALUATED

The matching parameters below are **initial values that have not been measured on SAMS data**.
No accuracy figure may be claimed (including the 90% project target) until the evaluation below has been run
on consented test data and the results are recorded in this file.

## What is implemented

| Item | Value | Where |
|---|---|---|
| Detector | YuNet 2023mar, score threshold 0.7 | `app/face_recognition/service.py` |
| Recognizer | SFace 2021dec, 128-d embedding | `app/face_recognition/service.py` |
| Similarity | Cosine similarity, best template per student | `app/face_recognition/matcher.py` |
| Match threshold | 0.363 (borrowed from the earlier FaceRecognition project, **unmeasured**) | `FACE_MATCH_THRESHOLD` in `.env` |
| Margin (best vs. second best) | 0.0 (disabled) | `FACE_MATCH_MARGIN` |
| Review band | 0.05 below the threshold goes to "needs review" | `FACE_REVIEW_BAND` |
| Enrollment quality gate | detection score >= 0.9, face width >= 80 px (**unmeasured**) | `FACE_MIN_ENROLL_SCORE` |
| Minimum face size when recognizing | 60 px (**unmeasured**) | `app/services/recognition.py` |

Unrecognized faces are never assigned to a student. Existing records are never overwritten by recognition.

## What has been verified

- Unit tests (`python -m unittest discover -s tests -v`): matcher behavior, unknown handling, margin, empty gallery,
  review band, attendance status rule.
- NumPy cosine similarity equals `cv2.FaceRecognizerSF.match(..., FR_COSINE)` on real SFace embeddings.
- Evaluation script calculations were checked on synthetic embeddings only.

## What has NOT been verified

- False match rate and false reject rate on real faces.
- Behavior under classroom conditions (distance, lighting, several faces, masks, glasses).
- Whether the enrollment and probe quality limits are suitable.
- Resistance to photo/video spoofing: there is no liveness detection.

## How to run the evaluation

1. Collect photos of consenting people (see `scripts/evaluate_matching.py` for the folder layout).
2. Run `python -m scripts.evaluate_matching tmp\eval --enroll 5`.
3. Record below: test date, number of enrolled people and strangers, number of photos, conditions, and the result table.
4. Choose the threshold from the table, set `FACE_MATCH_THRESHOLD` in `.env`, and only then set `FACE_THRESHOLD_VALIDATED=true`.

## Results

_No results yet._