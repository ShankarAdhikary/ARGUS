"""Regression checks for cautious offline FIR name suggestions."""

from difflib import SequenceMatcher

import pytest

from rapidfuzz import fuzz

from resolve_scoring import score_name_candidate
from text_extraction import _regex_fallback


@pytest.fixture(autouse=True)
def realistic_ratio(monkeypatch):
    monkeypatch.setattr(fuzz, "ratio", lambda left, right: 100 * SequenceMatcher(None, left, right).ratio())


def test_similar_distinct_names_only_get_review_suggestion():
    for left, right in (
        ("Ramesh Kumar", "Rajesh Kumar"),
        ("Amit Kumar", "Amita Kumar"),
        ("रमेश कुमार", "Rajesh Kumar"),
    ):
        suggestion = score_name_candidate(left, right)
        assert suggestion is not None
        assert suggestion["suggested"] == "possible_match"


def test_canonical_alias_still_gets_merge_suggestion():
    suggestion = score_name_candidate("रमेश कुमार", "Rameshh Kumar")
    assert suggestion is not None
    assert suggestion["suggested"] == "merge"


def test_hindi_role_name_stops_at_sentence_boundary():
    result = _regex_fallback("आरोपी: रमेश कुमार। फोन ९८७६५४३२१०।")
    assert [(item.type, item.value) for item in result.entities] == [
        ("phone", "9876543210"), ("person", "रमेश कुमार")
    ]


def test_labelled_accounts_are_candidates_with_original_evidence():
    result = _regex_fallback("फोन ९८७६५४३२१०; बैंक खाता ८०१०००००००००।")
    account = next(item for item in result.entities if item.type == "financial_account")
    assert account.value == "801000000000"
    assert account.evidence == "बैंक खाता ८०१०००००००००"
    assert all(item.value != "9876543210" for item in result.entities if item.type == "financial_account")
