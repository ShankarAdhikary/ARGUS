"""Train an experimental Hindi entity model on the public HiNER collapsed corpus.

Download https://github.com/cfiltnlp/HiNER separately; raw corpus is never copied
into ARGUS. The source train/validation/test split is preserved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hiner_crf import sentence_features  # noqa: E402


def read_conll(path: Path, limit: int | None = None) -> list[tuple[list[str], list[str]]]:
    rows = []
    words, tags = [], []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            cells = line.strip().split()
            if not cells:
                if words:
                    rows.append((words, tags))
                    words, tags = [], []
                    if limit and len(rows) >= limit:
                        break
                continue
            if len(cells) != 2 or cells[1] not in {"O", "B-PERSON", "I-PERSON", "B-LOCATION", "I-LOCATION", "B-ORGANIZATION", "I-ORGANIZATION"}:
                raise ValueError(f"Unexpected HiNER row in {path.name}: {line[:100]!r}")
            words.append(cells[0])
            tags.append(cells[1])
    if words and (not limit or len(rows) < limit):
        rows.append((words, tags))
    return rows


def spans(tags: list[str]) -> set[tuple[int, int, str]]:
    result = set()
    begin, kind = None, None
    for index, tag in enumerate([*tags, "O"]):
        prefix, _, next_kind = tag.partition("-")
        if begin is not None and (prefix in {"B", "O"} or next_kind != kind):
            result.add((begin, index, kind))
            begin, kind = None, None
        if prefix == "B" or (prefix == "I" and begin is None):
            begin, kind = index, next_kind
    return result


def remove_exact_overlap(rows: list[tuple[list[str], list[str]]], earlier: set[tuple[str, ...]]) -> tuple[list[tuple[list[str], list[str]]], int]:
    distinct = []
    dropped = 0
    for words, tags in rows:
        key = tuple(words)
        if key in earlier:
            dropped += 1
        else:
            earlier.add(key)
            distinct.append((words, tags))
    return distinct, dropped


def evaluate(model, rows: list[tuple[list[str], list[str]]]) -> dict:
    counts = Counter()
    for tokens, gold in rows:
        predicted = model.predict_single(sentence_features(tokens))
        correct, found = spans(gold), spans(predicted)
        counts["tp"] += len(correct & found)
        counts["fp"] += len(found - correct)
        counts["fn"] += len(correct - found)
    precision = counts["tp"] / (counts["tp"] + counts["fp"]) if counts["tp"] + counts["fp"] else 0
    recall = counts["tp"] / (counts["tp"] + counts["fn"]) if counts["tp"] + counts["fn"] else 0
    return {"sentences": len(rows), "tp": counts["tp"], "fp": counts["fp"], "fn": counts["fn"],
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True, help="HiNER repository's data/collapsed directory")
    parser.add_argument("--output", type=Path, default=ROOT / "uploads/models/hiner-crf.pkl")
    parser.add_argument("--max-train", type=int, default=10000)
    parser.add_argument("--max-validation", type=int, default=1000)
    parser.add_argument("--max-test", type=int, default=2000)
    parser.add_argument("--iterations", type=int, default=40)
    args = parser.parse_args()
    if min(args.max_train, args.max_validation, args.max_test, args.iterations) <= 0:
        parser.error("limits and iterations must be positive")
    import sklearn_crfsuite

    paths = {split: args.dataset / f"{split}.conll" for split in ("train", "validation", "test")}
    if not all(path.is_file() for path in paths.values()):
        parser.error("Expected train.conll, validation.conll, test.conll in --dataset")
    train = read_conll(paths["train"], args.max_train)
    validation = read_conll(paths["validation"], args.max_validation)
    test = read_conll(paths["test"], args.max_test)
    earlier = {tuple(words) for words, _ in train}
    validation, validation_overlap = remove_exact_overlap(validation, earlier)
    test, test_overlap = remove_exact_overlap(test, earlier)
    model = sklearn_crfsuite.CRF(algorithm="lbfgs", c1=0.1, c2=0.1, max_iterations=args.iterations,
                                all_possible_transitions=True)
    model.fit([sentence_features(words) for words, _ in train], [tags for _, tags in train])
    report = {"dataset": "HiNER collapsed (real Hindi government web text; not FIRs)",
              "dataset_url": "https://github.com/cfiltnlp/HiNER", "dataset_license": "CC-BY-SA-4.0",
              "source_sha256": {split: hashlib.sha256(path.read_bytes()).hexdigest() for split, path in paths.items()},
              "training_sentences": len(train), "iterations": args.iterations,
              "exact_overlap_excluded": {"validation": validation_overlap, "test": test_overlap},
              "validation": evaluate(model, validation), "test": evaluate(model, test),
              "scope": ["person", "location", "organization"],
              "limitations": "Not evaluated on real FIRs; does not extract phone, roles, legal sections or relationships."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("wb") as stream:
        pickle.dump(model, stream, protocol=pickle.HIGHEST_PROTOCOL)
    args.output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"model": str(args.output), **report}, indent=2))


if __name__ == "__main__":
    main()
