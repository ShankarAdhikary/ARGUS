"""Review-gated FIR field suggestions. Models never write facts to the case graph."""

from __future__ import annotations

import hashlib
import fcntl
import json
import os
import pickle
import tempfile
from pathlib import Path

LABELS = ("police_station", "year", "statutes", "complainant")
MODEL_DIR = Path(__file__).resolve().parent / "uploads" / "models" / "fir_fields"
SOURCE = "https://github.com/LegalDocumentProcessing/FIR_Dataset_ICDAR2023"


def public_rows(path: Path) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    items = json.loads(raw)
    if not isinstance(items, list):
        raise ValueError("FIR_details.json must be a list")
    rows = []
    for item in items:
        if not isinstance(item, dict) or item.get("category_id") not in range(4):
            continue
        value = item.get("text")
        name = item.get("image_name")
        if isinstance(value, str) and value.strip() and isinstance(name, str) and name:
            rows.append({"document": name, "text": value.strip()[:500], "label": LABELS[item["category_id"]]})
    if not rows:
        raise ValueError("No labelled FIR fields found")
    return rows, hashlib.sha256(raw).hexdigest()


def split_documents(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Stable document holdout: no annotations from the same scan cross the split."""
    train, holdout = [], []
    for row in rows:
        bucket = int(hashlib.sha256(row["document"].encode()).hexdigest()[:8], 16) % 5
        (holdout if bucket == 0 else train).append(row)
    if {r["document"] for r in train} & {r["document"] for r in holdout}:
        raise ValueError("Document leakage")
    if set(LABELS) - {r["label"] for r in train} or set(LABELS) - {r["label"] for r in holdout}:
        raise ValueError("Holdout lacks a field class")
    return train, holdout


def _fit(rows: list[dict]):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    model = make_pipeline(TfidfVectorizer(analyzer="char", ngram_range=(2, 4), min_df=1,
                                           max_features=30000),
                          LogisticRegression(max_iter=300, class_weight="balanced"))
    model.fit([r["text"] for r in rows], [r["label"] for r in rows])
    return model


def _metrics(model, holdout: list[dict]) -> dict:
    from sklearn.metrics import classification_report

    gold = [r["label"] for r in holdout]
    predicted = model.predict([r["text"] for r in holdout])
    report = classification_report(gold, predicted, labels=list(LABELS), output_dict=True, zero_division=0)
    return {"samples": len(holdout), "documents": len({r["document"] for r in holdout}),
            "macro_f1": round(report["macro avg"]["f1-score"], 4),
            "per_field": {label: {"precision": round(report[label]["precision"], 4),
                                   "recall": round(report[label]["recall"], 4),
                                   "f1": round(report[label]["f1-score"], 4),
                                   "support": int(report[label]["support"])} for label in LABELS}}


def _save_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".fir-model-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _path(jurisdiction: str | None = None) -> Path:
    if jurisdiction is None:
        return MODEL_DIR / "public.pkl"
    return MODEL_DIR / f"local-{hashlib.sha256(jurisdiction.encode()).hexdigest()[:20]}.pkl"


def train_public(annotations: Path) -> dict:
    rows, digest = public_rows(annotations)
    train, holdout = split_documents(rows)
    model = _fit(train)
    metrics = _metrics(model, holdout)
    train_texts = {r["text"].casefold() for r in train}
    repeated_holdout = sum(r["text"].casefold() in train_texts for r in holdout)
    record = {"source": SOURCE, "source_sha256": digest,
              "license_note": "Repository README has an MIT-style notice for Software; dataset/image reuse scope should be confirmed before operational use",
              "training_documents": len({r["document"] for r in train}), "training_fields": len(train),
              "holdout": metrics, "holdout_exact_text_seen_in_training": repeated_holdout,
              "scope": "Four-way classification of provided field transcripts; OCR and field localisation not evaluated",
              "limitations": "No other class; repeated field text in holdout; suggestions require human review. No accused, victim or incident labels."}
    _save_atomic(_path(), pickle.dumps({"model": model, "report": record}, protocol=pickle.HIGHEST_PROTOCOL))
    _save_atomic(_path().with_suffix(".json"), (json.dumps(record, indent=2) + "\n").encode())
    return record


def load(jurisdiction: str | None = None) -> dict | None:
    path = _path(jurisdiction)
    if not path.is_file():
        path = _path()
    if not path.is_file():
        return None
    # Only load trusted service-generated artifacts from this fixed directory, never uploads.
    with path.open("rb") as stream:
        return pickle.load(stream)


def suggest(lines: list[dict], jurisdiction: str) -> list[dict]:
    artifact = load(jurisdiction)
    if artifact is None:
        return []
    model = artifact["model"]
    texts = [str(line["text"])[:500] for line in lines]
    probabilities = model.predict_proba(texts)
    predictions = []
    for line, row in zip(lines, probabilities):
        choice = int(row.argmax())
        score = float(row[choice])
        predictions.append({"page": line["page"], "line": line["line"],
                            "field": str(model.classes_[choice]) if score >= 0.90 and model.classes_[choice] in LABELS else None,
                            "score": round(score, 3), "review_required": True})
    return predictions


def retrain_from_reviews(annotations: Path, jurisdiction: str, reviewed: list[dict]) -> dict:
    """Promote only when the immutable public holdout is no worse than the current model."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    with (MODEL_DIR / ".training.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            return _retrain_locked(annotations, jurisdiction, reviewed)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _retrain_locked(annotations: Path, jurisdiction: str, reviewed: list[dict]) -> dict:
    rows, digest = public_rows(annotations)
    train, holdout = split_documents(rows)
    accepted = []
    for row in reviewed:
        if (row.get("label") in LABELS or row.get("label") is None) and isinstance(row.get("text"), str) and row["text"].strip():
            accepted.append({"document": str(row["document"]), "text": row["text"].strip()[:500],
                             "label": row["label"] or "other"})
    if not accepted:
        return {"status": "waiting_for_reviewed_fields", "reviewed_fields": 0}
    current = load(jurisdiction)
    if current is None:
        raise ValueError("Train the public baseline first")
    candidate = _fit(train + accepted)
    metrics = _metrics(candidate, holdout)
    previous = current["report"]["holdout"]
    safe = metrics["macro_f1"] >= previous["macro_f1"] - 0.0001 and all(
        metrics["per_field"][label]["recall"] >= previous["per_field"][label]["recall"] - 0.0001
        for label in LABELS)
    report = {"status": "promoted" if safe else "rejected", "source_sha256": digest,
              "reviewed_fields": len(accepted), "holdout": metrics, "previous_holdout": previous,
              "jurisdiction_sha256": hashlib.sha256(jurisdiction.encode()).hexdigest()}
    if safe:
        _save_atomic(_path(jurisdiction), pickle.dumps({"model": candidate, "report": report}, protocol=pickle.HIGHEST_PROTOCOL))
        _save_atomic(_path(jurisdiction).with_suffix(".json"), (json.dumps(report, indent=2) + "\n").encode())
    return report
