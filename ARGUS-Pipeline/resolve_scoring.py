"""Pure name-candidate scoring shared by the API and offline evaluation."""

from rapidfuzz import fuzz

from indic_text import canonical_name


def score_name_candidate(name: str, candidate: str) -> dict | None:
    """Return the existing /resolve/check suggestion, or None when omitted."""
    if candidate.lower() == name.lower():
        return None
    name_key = canonical_name(name)
    candidate_key = canonical_name(candidate)
    same_canonical = bool(name_key) and name_key == candidate_key
    similarity = max(
        fuzz.ratio(name.lower(), candidate.lower()),
        fuzz.ratio(name_key, candidate_key) if name_key and candidate_key else 0,
    ) / 100.0
    if similarity <= 0.5:
        return None
    rounded = round(similarity, 2)
    return {
        "candidate": candidate,
        "similarity": rounded,
        "match_type": "transliteration_match" if same_canonical else "fuzzy_name",
        "canonical": candidate_key,
        "resolution": "review",
        # A high edit similarity alone can confuse distinct people such as
        # Ramesh Kumar and Rajesh Kumar. Keep those as review candidates.
        "suggested": "merge" if same_canonical else "possible_match",
        "label": "investigative lead — verify before use",
    }
