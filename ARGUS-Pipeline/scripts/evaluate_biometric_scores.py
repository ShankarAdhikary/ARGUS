"""Independent score-level audit for fingerprint, face, voice and iris matchers.

Input CSV columns: modality, split, probe_id, gallery_id, probe_subject_id,
gallery_subject_id, score.  `split` is calibration or test. Higher scores must
mean more similar. The caller must score every planned comparison with the
same frozen model and preprocessing used by the API; this script does not train
a model or create scores. Keep the raw images/audio out of this report.

Example:
    python scripts/evaluate_biometric_scores.py scores.csv --dataset "NIST SD 301" \
        --model-id "model-and-checksum" --output-dir reports/biometrics
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

MODALITIES = ("fingerprint", "face", "voice", "iris")
FIELDS = {"modality", "split", "probe_id", "gallery_id", "probe_subject_id", "gallery_subject_id", "score"}
TARGET_FMR = 0.0001
MIN_CALIBRATION_IMPOSTORS = 100_000  # about ten expected errors at a 1-in-10,000 operating point


def upper_95(errors: int, count: int) -> float | None:
    """Conservative Wilson upper bound; the zero-error case uses the rule of three."""
    if count <= 0:
        return None
    if errors == 0:
        return min(1.0, 3.0 / count)
    z = 1.96
    p = errors / count
    d = 1 + z * z / count
    return min(1.0, (p + z * z / (2 * count) + z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count))) / d)


def load_scores(path: Path) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    rows = list(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    if not rows or not FIELDS <= set(rows[0]):
        raise ValueError(f"Scores CSV needs columns: {', '.join(sorted(FIELDS))}")
    clean = []
    seen = set()
    probe_subjects = {}
    gallery_subjects = {}
    subjects = {"calibration": set(), "test": set()}
    for line, row in enumerate(rows, 2):
        modality = row["modality"].strip().lower()
        split = row["split"].strip().lower()
        if modality not in MODALITIES or split not in subjects:
            raise ValueError(f"Line {line}: invalid modality or split")
        identifiers = {k: row[k].strip() for k in ("probe_id", "gallery_id", "probe_subject_id", "gallery_subject_id")}
        if not all(identifiers.values()):
            raise ValueError(f"Line {line}: blank image/audio or subject identifier")
        try:
            score = float(row["score"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Line {line}: invalid score") from exc
        if not math.isfinite(score):
            raise ValueError(f"Line {line}: score must be finite")
        key = (modality, split, identifiers["probe_id"], identifiers["gallery_id"])
        if key in seen:
            raise ValueError(f"Line {line}: duplicate comparison")
        if identifiers["probe_id"] == identifiers["gallery_id"]:
            raise ValueError(f"Line {line}: self-comparison is not an independent biometric trial")
        seen.add(key)
        for known, key_id, subject in (
            (probe_subjects, (modality, split, identifiers["probe_id"]), identifiers["probe_subject_id"]),
            (gallery_subjects, (modality, split, identifiers["gallery_id"]), identifiers["gallery_subject_id"]),
        ):
            if key_id in known and known[key_id] != subject:
                raise ValueError(f"Line {line}: inconsistent subject label for one sample")
            known[key_id] = subject
        subjects[split].add((modality, identifiers["probe_subject_id"]))
        subjects[split].add((modality, identifiers["gallery_subject_id"]))
        clean.append({"modality": modality, "split": split, **identifiers, "score": score,
                      "genuine": identifiers["probe_subject_id"] == identifiers["gallery_subject_id"]})
    overlap = subjects["calibration"] & subjects["test"]
    if overlap:
        raise ValueError(f"Calibration/test subject leakage: {len(overlap)} overlapping modality-subject IDs")
    return clean, hashlib.sha256(raw).hexdigest()


def verify_complete_gallery(test: list[dict]) -> None:
    """A claimed 1:N trial must score every probe against the same entire frozen gallery."""
    by_probe: dict[str, set[str]] = defaultdict(set)
    probe_subjects: dict[str, str] = {}
    gallery_subjects: dict[str, str] = {}
    for row in test:
        probe, gallery = row["probe_id"], row["gallery_id"]
        by_probe[probe].add(gallery)
        for known, item, subject in ((probe_subjects, probe, row["probe_subject_id"]),
                                     (gallery_subjects, gallery, row["gallery_subject_id"])):
            if item in known and known[item] != subject:
                raise ValueError("Inconsistent subject label in the claimed full gallery")
            known[item] = subject
    galleries = list(by_probe.values())
    if galleries and any(group != galleries[0] for group in galleries[1:]):
        raise ValueError("--complete-gallery requires every test probe to have scores against the same gallery IDs")


def analyse(rows: list[dict], target_fmr: float = TARGET_FMR, complete_gallery: bool = False) -> dict:
    if not 0 < target_fmr < 1:
        raise ValueError("Target FMR must be between zero and one")
    report = {}
    for modality in MODALITIES:
        selected = [r for r in rows if r["modality"] == modality]
        calibration = [r for r in selected if r["split"] == "calibration"]
        test = [r for r in selected if r["split"] == "test"]
        if complete_gallery:
            verify_complete_gallery(test)
        cal_imp = sorted((r["score"] for r in calibration if not r["genuine"]), reverse=True)
        test_imp = [r for r in test if not r["genuine"]]
        test_gen = [r for r in test if r["genuine"]]
        base = {"calibration_comparisons": len(calibration), "calibration_impostors": len(cal_imp),
                "test_comparisons": len(test), "test_impostors": len(test_imp), "test_genuine": len(test_gen)}
        minimum = max(MIN_CALIBRATION_IMPOSTORS, math.ceil(10 / target_fmr))
        if len(cal_imp) < minimum or not any(r["genuine"] for r in calibration) or not test_imp or not test_gen:
            report[modality] = {**base, "status": "insufficient_data", "threshold": None,
                                "reason": f"Need at least {minimum} calibration impostor scores, calibration genuine scores, and both test classes."}
            continue
        allowed = math.floor(target_fmr * len(cal_imp))
        threshold = math.nextafter(cal_imp[allowed], math.inf) if allowed < len(cal_imp) else -math.inf
        false_matches = sum(r["score"] >= threshold for r in test_imp)
        false_nonmatches = sum(r["score"] < threshold for r in test_gen)
        fmr = false_matches / len(test_imp)
        upper = upper_95(false_matches, len(test_imp))
        # Open-set search: a probe whose identity is absent from its gallery is falsely identified
        # if *any* gallery score reaches the frozen threshold. This is distinct from pairwise FMR.
        by_probe = defaultdict(list)
        if complete_gallery:
            for r in test:
                by_probe[r["probe_id"]].append(r)
        open_set = [group for group in by_probe.values() if not any(r["genuine"] for r in group)]
        false_identifications = sum(any(r["score"] >= threshold for r in group) for group in open_set)
        report[modality] = {**base, "status": "measured", "threshold": threshold,
                            "test_false_matches": false_matches, "test_fmr": fmr, "test_fmr_upper_95": upper,
                            "test_false_nonmatches": false_nonmatches, "test_fnmr": false_nonmatches / len(test_gen),
                            "open_set_probes": len(open_set) if complete_gallery else None,
                            "open_set_false_identifications": false_identifications if complete_gallery else None,
                            "open_set_fpir": false_identifications / len(open_set) if open_set else None,
                            "open_set_fpir_upper_95": upper_95(false_identifications, len(open_set)) if complete_gallery and open_set else None,
                            "target_fmr_met_with_95pct_bound": upper is not None and upper <= target_fmr}
    return report


def markdown(report: dict) -> str:
    lines = ["# Biometric score evaluation", "", f"Generated: {report['created_at']}",
             f"Dataset: {report['dataset']}", f"Model: {report['model_id']}",
             f"Scores SHA-256: `{report['scores_sha256']}`", "",
             "Thresholds were selected from calibration subjects only. Test subjects are disjoint.",
             "The target is pairwise false match rate; open-set false positive identification rate is reported",
             "only when the input contains the full gallery for every test probe.",
             "Repeated comparisons involving the same people are correlated. The Wilson bound is descriptive,",
             "not a substitute for an independent subject-level confidence analysis or deployment validation.", "",
             "| Modality | Status | Test impostors | False matches | FMR | 95% upper | FNMR | Open-set FPIR | FPIR 95% upper | Pairwise target supported |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for name, item in report["modalities"].items():
        fmt = lambda v: "—" if v is None else f"{v:.6%}"
        lines.append(f"| {name} | {item['status']} | {item['test_impostors']} | {item.get('test_false_matches', '—')} | "
                     f"{fmt(item.get('test_fmr'))} | {fmt(item.get('test_fmr_upper_95'))} | "
                     f"{fmt(item.get('test_fnmr'))} | {fmt(item.get('open_set_fpir'))} | {fmt(item.get('open_set_fpir_upper_95'))} | "
                     f"{'yes' if item.get('target_fmr_met_with_95pct_bound') else 'no'} |")
    lines += ["", "## Limits", "", "Public benchmark results do not establish accuracy on local police sensors,",
              "crime-scene latent prints, telephone intercepts, or the population used in deployment.",
              "A laboratory reviewer must inspect false matches, false nonmatches, input quality, and subgroup results.", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("--dataset", required=True, help="Dataset name and version")
    parser.add_argument("--model-id", required=True, help="Frozen model and preprocessing version/checksum")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--target-fmr", type=float, default=TARGET_FMR)
    parser.add_argument("--complete-gallery", action="store_true", help="Assert every test probe was scored against its entire gallery")
    args = parser.parse_args()
    rows, checksum = load_scores(args.scores)
    result = {"created_at": datetime.now(timezone.utc).isoformat(), "dataset": args.dataset,
              "model_id": args.model_id, "scores_sha256": checksum, "target_fmr": args.target_fmr,
              "modalities": analyse(rows, args.target_fmr, complete_gallery=args.complete_gallery)}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "biometric_scores.json").write_text(json.dumps(result, indent=2) + "\n")
    (args.output_dir / "biometric_scores.md").write_text(markdown(result))
    print(f"Wrote {args.output_dir / 'biometric_scores.md'}")


if __name__ == "__main__":
    main()
