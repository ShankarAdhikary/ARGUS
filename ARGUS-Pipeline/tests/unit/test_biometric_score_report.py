"""Independent biometric evaluation must reject leakage and unearned accuracy claims."""

import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def evaluator():
    path = Path(__file__).resolve().parents[2] / "scripts" / "evaluate_biometric_scores.py"
    spec = importlib.util.spec_from_file_location("evaluate_biometric_scores", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rejects_subject_leakage_between_calibration_and_test(evaluator, tmp_path):
    scores = tmp_path / "scores.csv"
    scores.write_text("modality,split,probe_id,gallery_id,probe_subject_id,gallery_subject_id,score\n"
                      "face,calibration,p1,g1,A,B,0.1\n"
                      "face,test,p2,g2,A,C,0.2\n")
    with pytest.raises(ValueError, match="subject leakage"):
        evaluator.load_scores(scores)


def test_rejects_self_comparison_and_inconsistent_sample_identity(evaluator, tmp_path):
    scores = tmp_path / "scores.csv"
    header = "modality,split,probe_id,gallery_id,probe_subject_id,gallery_subject_id,score\n"
    scores.write_text(header + "face,test,s1,s1,A,A,0.9\n")
    with pytest.raises(ValueError, match="self-comparison"):
        evaluator.load_scores(scores)
    scores.write_text(header + "face,test,p1,g1,A,B,0.2\nface,test,p1,g2,C,D,0.1\n")
    with pytest.raises(ValueError, match="inconsistent subject label"):
        evaluator.load_scores(scores)


def test_small_benchmark_cannot_claim_one_in_ten_thousand(evaluator):
    rows = [{"modality": "face", "split": "calibration", "probe_id": "p1", "gallery_id": "g1",
             "probe_subject_id": "a", "gallery_subject_id": "b", "score": 0.2, "genuine": False},
            {"modality": "face", "split": "test", "probe_id": "p2", "gallery_id": "g2",
             "probe_subject_id": "c", "gallery_subject_id": "d", "score": 0.1, "genuine": False}]
    result = evaluator.analyse(rows)
    assert result["face"]["status"] == "insufficient_data"
    assert result["face"]["threshold"] is None
    assert result["iris"]["status"] == "insufficient_data"


def test_threshold_is_frozen_before_held_out_test(evaluator, monkeypatch):
    monkeypatch.setattr(evaluator, "MIN_CALIBRATION_IMPOSTORS", 1)
    row = lambda split, probe, gallery, ps, gs, score: {
        "modality": "face", "split": split, "probe_id": probe, "gallery_id": gallery,
        "probe_subject_id": ps, "gallery_subject_id": gs, "score": score, "genuine": ps == gs,
    }
    calibration = [row("calibration", f"p{i}", f"g{i}", "a", "b", 0.1 + i / 1000) for i in range(20)]
    calibration.append(row("calibration", "p-same", "g-same", "a", "a", 0.8))
    test = [row("test", "p-test", f"g-test-{i}", "x", "c" if i == 0 else "d", 0.05) for i in range(30)]
    test += [row("test", "p-genuine", f"g-test-{i}", "c", "c" if i == 0 else "d", 0.9 if i == 0 else 0.05) for i in range(30)]
    result = evaluator.analyse(calibration + test, target_fmr=0.5, complete_gallery=True)["face"]
    assert result["status"] == "measured"
    assert result["test_false_matches"] == 0
    assert result["test_false_nonmatches"] == 0
    assert result["open_set_probes"] == 1
    assert result["open_set_false_identifications"] == 0
    assert abs(result["test_fmr_upper_95"] - 3 / 59) < 1e-12
    assert result["open_set_fpir_upper_95"] == 1.0


def test_full_gallery_claim_rejects_missing_comparisons(evaluator):
    rows = [
        {"modality": "face", "split": "test", "probe_id": probe, "gallery_id": gallery,
         "probe_subject_id": probe, "gallery_subject_id": gallery, "score": 0.1, "genuine": False}
        for probe, gallery in (("p1", "g1"), ("p1", "g2"), ("p2", "g1"))
    ]
    with pytest.raises(ValueError, match="same gallery IDs"):
        evaluator.analyse(rows, complete_gallery=True)
