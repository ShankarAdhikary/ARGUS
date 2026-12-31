"""Optional Hindi PER/LOC/ORG extractor trained on the public HiNER corpus.

The model handles whitespace-tokenized Hindi text. It does not learn FIR roles,
phone numbers, legal sections, or relationships.
"""

from __future__ import annotations

import re
from pathlib import Path


def token_features(tokens: list[str], index: int) -> dict[str, object]:
    word = tokens[index]
    features: dict[str, object] = {
        "bias": 1.0,
        "word": word,
        "lower": word.lower(),
        "prefix1": word[:1],
        "prefix2": word[:2],
        "suffix1": word[-1:],
        "suffix2": word[-2:],
        "suffix3": word[-3:],
        "digit": word.isdigit(),
        "length": min(len(word), 20),
    }
    for offset in (-2, -1, 1, 2):
        other = index + offset
        key = f"context{offset}"
        if 0 <= other < len(tokens):
            neighbor = tokens[other]
            features[key] = neighbor.lower()
            features[f"{key}_suffix2"] = neighbor[-2:]
        else:
            features[f"{key}_boundary"] = True
    return features


def sentence_features(tokens: list[str]) -> list[dict[str, object]]:
    return [token_features(tokens, index) for index in range(len(tokens))]


def predict_entities(text: str, model) -> list[dict]:
    """Return source-backed spans. Load the model only from a trusted local path."""
    matches = list(re.finditer(r"\S+", text))
    if not matches:
        return []
    tokens = [match.group() for match in matches]
    tags = model.predict_single(sentence_features(tokens))
    label_map = {"PERSON": "person", "LOCATION": "location", "ORGANIZATION": "organization"}
    entities: list[dict] = []
    start = None
    kind = None

    def close(end_index: int) -> None:
        nonlocal start, kind
        if start is not None and kind is not None:
            begin, end = matches[start].start(), matches[end_index - 1].end()
            value = text[begin:end]
            entities.append({"type": label_map[kind], "value": value, "evidence": value,
                             "start": begin, "end": end})
        start = kind = None

    for index, tag in enumerate([*tags, "O"]):
        prefix, _, next_kind = tag.partition("-")
        if prefix == "B" or prefix == "O" or next_kind != kind:
            close(index)
        if prefix == "B" and next_kind in label_map:
            start, kind = index, next_kind
        elif prefix == "I" and start is None and next_kind in label_map:
            start, kind = index, next_kind
    return entities


def load_model(path: str | Path):
    import pickle

    with Path(path).open("rb") as stream:
        return pickle.load(stream)  # noqa: S301 - trusted local artifact, never an upload
