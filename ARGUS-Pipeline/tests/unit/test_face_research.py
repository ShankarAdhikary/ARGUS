"""Research scoring must preserve subject and session separation before any accuracy claim."""

import csv

import pytest

from scripts.evaluate_face_research import load_manifest, score_rows


def write_manifest(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["path", "subject_id", "split", "role", "session"])
        writer.writeheader()
        writer.writerows(rows)


def test_face_manifest_rejects_subject_and_capture_leakage(tmp_path):
    path = tmp_path / "manifest.csv"
    rows = [
        {"path": "a1.jpg", "subject_id": "A", "split": "calibration", "role": "gallery", "session": "1"},
        {"path": "a2.jpg", "subject_id": "A", "split": "calibration", "role": "probe", "session": "2"},
        {"path": "b1.jpg", "subject_id": "B", "split": "test", "role": "gallery", "session": "1"},
        {"path": "b2.jpg", "subject_id": "B", "split": "test", "role": "probe", "session": "2"},
    ]
    write_manifest(path, rows)
    assert len(load_manifest(path)[0]) == 4
    rows[3]["subject_id"] = "A"
    write_manifest(path, rows)
    with pytest.raises(ValueError, match="subject leakage"):
        load_manifest(path)
    rows[3]["subject_id"] = "B"
    rows[3]["session"] = "1"
    write_manifest(path, rows)
    with pytest.raises(ValueError, match="share a capture session"):
        load_manifest(path)


def test_face_scores_include_every_gallery_member_for_each_probe(tmp_path):
    path = tmp_path / "manifest.csv"
    rows = [
        {"path": f"{split}-{role}-{subject}.jpg", "subject_id": subject, "split": split,
         "role": role, "session": "1" if role == "gallery" else "2"}
        for split, people in (("calibration", ("A", "B")), ("test", ("C", "D")))
        for role in ("gallery", "probe") for subject in people
    ]
    write_manifest(path, rows)
    parsed, _ = load_manifest(path)
    vectors = {r["sample_id"]: [1.0, 0.0] if r["subject_id"] in {"A", "C"} else [0.0, 1.0] for r in parsed}
    scored = score_rows(parsed, vectors)
    assert len(scored) == 8
    assert sum(r["probe_subject_id"] == r["gallery_subject_id"] for r in scored) == 4
    assert all(r["score"] == (1.0 if r["probe_subject_id"] == r["gallery_subject_id"] else 0.0) for r in scored)
