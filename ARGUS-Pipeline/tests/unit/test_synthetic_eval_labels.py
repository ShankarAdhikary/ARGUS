"""Guard the fixed evaluation labels against overlap and impossible annotations."""

import json
from pathlib import Path

from indic_text import normalise_text_digits


DATA = Path(__file__).resolve().parents[2] / "data" / "evaluation"


def _rows(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines()]


def test_fir_labels_are_reviewable_and_holdout_is_identity_disjoint():
    rows = _rows("firs.jsonl")
    assert len(rows) == len({row["id"] for row in rows}) == 150
    assert {language: sum(row["language"] == language for row in rows)
            for language in ("english", "hindi", "mixed")} == {"english": 50, "hindi": 50, "mixed": 50}
    assert sum(row["split"] == "holdout" for row in rows) == 30
    by_split = {split: {row["person_id"] for row in rows if row["split"] == split}
                for split in ("development", "holdout")}
    assert not by_split["development"] & by_split["holdout"]
    for row in rows:
        text = row["text"]
        assert all(name in text for name in row["gold"]["person"])
        normalised = normalise_text_digits(text)
        assert all(number in normalised for number in row["gold"]["phone"] + row["gold"]["account"])
        assert row["gold"]["legal_section"]


def test_name_pair_labels_have_balanced_positive_and_similar_negative_cases():
    rows = _rows("name_pairs.jsonl")
    assert len(rows) == len({row["id"] for row in rows}) == 300
    assert sum(row["split"] == "holdout" for row in rows) == 60
    for language in ("english", "hindi", "mixed"):
        subset = [row for row in rows if row["language"] == language]
        assert len(subset) == 100
        assert sum(row["same_person"] for row in subset) == 50
        assert all(row["query"] and row["candidate"] and row["query"] != row["candidate"] for row in subset)
