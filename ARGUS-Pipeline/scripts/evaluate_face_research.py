"""Score a licensed face corpus with ARGUS's ArcFace/RetinaFace pipeline.

Research report only: this never writes a live matching threshold. A manifest CSV
must contain path, subject_id, split (calibration/test), role (gallery/probe),
and session. Subjects must be disjoint between splits; genuine probe/gallery
images must come from different capture sessions. All usable probes are scored
against every usable gallery image in their split, including open-set probes.

Keep source images and the output directory outside Git. Example:
    python scripts/evaluate_face_research.py --manifest /data/faces/manifest.csv \
        --image-root /data/faces --dataset 'approved source/version' \
        --output-dir /data/face-report
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import evaluate_biometric_scores as audit

REQUIRED = {"path", "subject_id", "split", "role", "session"}


def load_manifest(path: Path) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    rows = list(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    if not rows or not REQUIRED <= set(rows[0]):
        raise ValueError(f"Manifest needs columns: {', '.join(sorted(REQUIRED))}")
    seen_paths: set[str] = set()
    subjects = {"calibration": set(), "test": set()}
    for line, row in enumerate(rows, 2):
        for field in REQUIRED:
            row[field] = (row[field] or "").strip()
            if not row[field]:
                raise ValueError(f"Line {line}: blank {field}")
        relative = Path(row["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Line {line}: path must stay under --image-root")
        if row["split"] not in subjects or row["role"] not in {"gallery", "probe"}:
            raise ValueError(f"Line {line}: invalid split or role")
        if row["path"] in seen_paths:
            raise ValueError(f"Line {line}: duplicate image path")
        seen_paths.add(row["path"])
        subjects[row["split"]].add(row["subject_id"])
        row["sample_id"] = hashlib.sha256(row["path"].encode()).hexdigest()[:20]
    if subjects["calibration"] & subjects["test"]:
        raise ValueError("Calibration/test subject leakage")
    for split in subjects:
        gallery = [r for r in rows if r["split"] == split and r["role"] == "gallery"]
        probes = [r for r in rows if r["split"] == split and r["role"] == "probe"]
        if not gallery or not probes:
            raise ValueError(f"{split}: need gallery and probe images")
        for probe in probes:
            if any(probe["subject_id"] == item["subject_id"] and probe["session"] == item["session"] for item in gallery):
                raise ValueError(f"{split}: same-subject probe and gallery share a capture session")
    return rows, hashlib.sha256(raw).hexdigest()


def embed_image(path: Path) -> list[float]:
    import cv2
    import numpy as np
    from deepface import DeepFace

    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("unreadable image")
    # Same 320x320 resize, ArcFace model and RetinaFace detector as /biometric/hunt.
    image = cv2.resize(image, (320, 320))
    result = DeepFace.represent(img_path=image, model_name="ArcFace", detector_backend="retinaface", enforce_detection=True)
    if len(result) != 1 or len(result[0]["embedding"]) != 512:
        raise ValueError("expected exactly one detected face and a 512-D ArcFace embedding")
    vector = np.asarray(result[0]["embedding"], dtype=np.float32)
    vector /= max(float(np.linalg.norm(vector)), 1e-12)
    return vector.tolist()


def score_rows(rows: list[dict], vectors: dict[str, list[float]]) -> list[dict]:
    scored = []
    for split in ("calibration", "test"):
        gallery = [r for r in rows if r["split"] == split and r["role"] == "gallery" and r["sample_id"] in vectors]
        probes = [r for r in rows if r["split"] == split and r["role"] == "probe" and r["sample_id"] in vectors]
        for probe in probes:
            for item in gallery:
                score = math.fsum(a * b for a, b in zip(vectors[probe["sample_id"]], vectors[item["sample_id"]]))
                scored.append({"modality": "face", "split": split, "probe_id": probe["sample_id"],
                               "gallery_id": item["sample_id"], "probe_subject_id": probe["subject_id"],
                               "gallery_subject_id": item["subject_id"], "score": score})
    return scored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--image-root", type=Path, required=True)
    parser.add_argument("--dataset", required=True, help="Dataset name, version and permitted research-use basis")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    rows, manifest_hash = load_manifest(args.manifest)
    vectors, refused = {}, []
    for index, row in enumerate(rows, 1):
        try:
            vectors[row["sample_id"]] = embed_image(args.image_root / row["path"])
        except (OSError, ValueError) as exc:
            refused.append({"sample_id": row["sample_id"], "reason": str(exc)[:120]})
        if index % 25 == 0:
            print(f"Face embeddings: {len(vectors)}/{index}", flush=True)
    scores = score_rows(rows, vectors)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    score_path = args.output_dir / "face_scores.csv"
    with score_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=sorted(audit.FIELDS))
        writer.writeheader()
        writer.writerows(scores)
    parsed, score_hash = audit.load_scores(score_path)
    result = audit.analyse(parsed, complete_gallery=True)["face"]
    report = {"dataset": args.dataset, "manifest_sha256": manifest_hash, "scores_sha256": score_hash,
              "pipeline": "ARGUS 320x320 BGR -> RetinaFace -> ArcFace -> unit-normalized cosine",
              "images": len(rows), "usable_images": len(vectors), "refused_images": len(refused),
              "calibration_file_written": False, "operationally_validated": False,
              "limitations": "Research-only corpus; independent device/population and full-gallery operational tests remain required.",
              "score_audit": result}
    (args.output_dir / "face_research_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"images": len(rows), "usable": len(vectors), "refused": len(refused),
                      "status": result["status"], "report": str(args.output_dir / 'face_research_report.json')}, indent=2))


if __name__ == "__main__":
    main()
