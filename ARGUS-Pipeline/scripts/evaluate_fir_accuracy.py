"""Measure the shipped offline FIR extractor and /resolve/check name scoring.

Usage: python scripts/evaluate_fir_accuracy.py [--split development|holdout|all]
The holdout is reported separately and must never be used to adjust rules.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# This offline CLI needs no deployment secrets; it deliberately imports in dev mode.
os.environ["ARGUS_ENV"] = "development"

import indic_ner  # noqa: E402
import text_extraction  # noqa: E402
from indic_text import canonical_name, extract_legal_sections, normalise_text_digits  # noqa: E402
from resolve_scoring import score_name_candidate  # noqa: E402

DATA = ROOT / "data" / "evaluation"
KINDS = ("person", "phone", "account", "legal_section")
LANGUAGES = ("english", "hindi", "mixed")


def read_rows(filename: str) -> list[dict]:
    with (DATA / filename).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def normalise(kind: str, value: object) -> str:
    if kind == "person":
        return canonical_name(str(value))
    if kind == "legal_section":
        section = str(value["section"]).upper().replace("-", "")  # type: ignore[index]
        return f"{value['act']}:{section}"  # type: ignore[index]
    return "".join(c for c in normalise_text_digits(str(value)) if c.isdigit())


def scores(counts: dict) -> dict:
    tp, fp, fn = (counts.get(key, 0) for key in ("tp", "fp", "fn"))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0}


def evaluate(split: str) -> dict:
    firs = read_rows("firs.jsonl")
    pairs = read_rows("name_pairs.jsonl")
    assert len(firs) == 150 and len(pairs) == 300
    assert {row["language"] for row in firs} == set(LANGUAGES)
    assert len({row["id"] for row in firs}) == 150
    assert len({row["id"] for row in pairs}) == 300
    assert sum(row["split"] == "holdout" for row in firs) == 30
    assert sum(row["split"] == "holdout" for row in pairs) == 60
    assert not ({row["person_id"] for row in firs if row["split"] == "holdout"} &
                {row["person_id"] for row in firs if row["split"] == "development"})

    # Explicitly block cloud calls and model downloads, regardless of configured API keys.
    text_extraction.active_provider = lambda: None
    indic_ner.is_enabled = lambda: False
    counts = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    errors = []
    selected_firs = [row for row in firs if split == "all" or row["split"] == split]
    selected_pairs = [row for row in pairs if split == "all" or row["split"] == split]
    methods = defaultdict(int)
    for row in selected_firs:
        extraction = text_extraction.extract_candidates(row["text"])
        if extraction.extraction_method != "regex_fallback":
            raise RuntimeError("Offline evaluation unexpectedly used a non-regex extractor")
        methods[extraction.extraction_method] += 1
        predicted = {kind: [] for kind in KINDS}
        for entity in extraction.entities:
            if entity.type in predicted:
                predicted[entity.type].append(entity.value)
            elif entity.type == "financial_account":
                predicted["account"].append(entity.value)
        predicted["legal_section"] = extract_legal_sections(row["text"])
        for kind in KINDS:
            gold = {normalise(kind, value) for value in row["gold"][kind]}
            found = {normalise(kind, value) for value in predicted[kind]}
            gold.discard("")
            found.discard("")
            bucket = counts[row["language"]][kind]
            bucket["tp"] += len(gold & found)
            bucket["fp"] += len(found - gold)
            bucket["fn"] += len(gold - found)
            for value in sorted(gold - found):
                errors.append({"id": row["id"], "split": row["split"], "language": row["language"],
                               "task": kind, "error": "missed", "value": value, "severity": 1.0})
            for value in sorted(found - gold):
                errors.append({"id": row["id"], "split": row["split"], "language": row["language"],
                               "task": kind, "error": "spurious", "value": value, "severity": 1.0})
    for row in selected_pairs:
        suggestion = score_name_candidate(row["query"], row["candidate"])
        predicted_merge = suggestion is not None and suggestion["suggested"] == "merge"
        bucket = counts[row["language"]]["name_resolution"]
        if predicted_merge and row["same_person"]:
            bucket["tp"] += 1
        elif predicted_merge:
            bucket["fp"] += 1
        elif row["same_person"]:
            bucket["fn"] += 1
        if predicted_merge != row["same_person"]:
            similarity = suggestion["similarity"] if suggestion else 0.0
            error_type = "false_merge_suggestion" if predicted_merge else "missed_match"
            errors.append({"id": row["id"], "split": row["split"], "language": row["language"],
                           "task": "name_resolution", "error": error_type,
                           "query": row["query"], "candidate": row["candidate"], "similarity": similarity,
                           "severity": 2.0 + similarity if predicted_merge else 1.0 + (1.0 - similarity)})
    result = {"split": split, "fir_count": len(selected_firs), "name_pair_count": len(selected_pairs),
              "cloud_ai": "disabled", "indic_ner": "disabled", "methods": dict(methods),
              "by_language": {lang: {kind: scores(counts[lang][kind]) for kind in (*KINDS, "name_resolution")}
                              for lang in LANGUAGES},
              "overall": {kind: scores({key: sum(counts[lang][kind][key] for lang in LANGUAGES)
                                        for key in ("tp", "fp", "fn")}) for kind in (*KINDS, "name_resolution")},
              "error_count": len(errors),
              "error_breakdown": dict(sorted(Counter(f"{error['task']}:{error['error']}" for error in errors).items())),
              "error_ranking": "False merge suggestions first (highest similarity), then missed matches, then extraction misses/spurious values; ties by ID.",
              "worst_20_errors": sorted(errors, key=lambda error: (-error["severity"], error["id"], error["task"]))[:20]}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "holdout", "all"), default="all")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = evaluate(args.split)
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
