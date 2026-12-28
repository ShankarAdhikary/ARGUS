"""Regression checks for untrusted identifiers, search text and upload limits."""

import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import main
import platform_api
import search_core


def test_sql_case_identifier_is_bound_as_a_parameter(monkeypatch):
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    context = MagicMock()
    context.__enter__.return_value = cursor
    monkeypatch.setattr(platform_api, "get_cursor", lambda **kwargs: context)
    attack = "synthetic' OR '1'='1"
    with pytest.raises(HTTPException) as error:
        platform_api._fetch_case_detail(attack)
    assert error.value.status_code == 404
    sql, values = cursor.execute.call_args.args
    assert attack not in sql and values == (attack,)


def test_cypher_name_query_never_interpolates_untrusted_text(monkeypatch):
    session = MagicMock()
    session.run.return_value = []
    driver = MagicMock()
    driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(platform_api, "_neo4j", driver)
    monkeypatch.setattr(platform_api, "log_action", MagicMock())
    attack = "synthetic'}) MATCH (n) DETACH DELETE n //"
    result = asyncio.run(platform_api.resolve_check(attack, current_user={"full_name": "Synthetic", "role": "investigator", "jurisdiction": "Central District"}))
    assert result == []
    cypher = session.run.call_args.args[0]
    assert attack not in cypher and "$scope" in cypher


def test_search_query_treats_special_characters_as_data_and_keeps_district_filter():
    attack = 'synthetic" OR *:(*)'
    query = search_core.scoped(search_core.firs_text_query(attack), "Central District")
    assert query["bool"]["filter"] == [{"term": {"jurisdiction.keyword": "Central District"}}]
    text = query["bool"]["must"][0]["bool"]["should"][0]["multi_match"]
    assert text["query"] == attack
    assert "query_string" not in str(query)


def test_dataset_upload_limit_is_enforced_without_content_length(monkeypatch):
    monkeypatch.setattr(main, "MAX_REQUEST_BYTES", 8)
    seen = []

    class SyntheticUpload:
        filename = "../../synthetic_fir.json"
        content_type = "application/json"

        async def read(self, n):
            seen.append(n)
            return b"x" * 9

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.ingest_dataset(file=SyntheticUpload(), case_id=None, justification=None,
                                        current_user={"full_name": "Synthetic Officer", "role": "admin", "jurisdiction": "State HQ"}))
    assert error.value.status_code == 413
    assert seen == [9]


def test_district_bulk_ingestion_is_refused_before_file_processing():
    with pytest.raises(HTTPException) as denied:
        main._require_state_ingest_scope({"role": "supervisor", "jurisdiction": "Central District"})
    assert denied.value.status_code == 403
    main._require_state_ingest_scope({"role": "admin", "jurisdiction": "State HQ"})


def test_fingerprint_enrolment_cannot_attach_to_foreign_fir(monkeypatch):
    monkeypatch.setattr(main, "_fp_fir_jurisdiction", lambda fir_id: "Harbor Division")

    class UnreadFile:
        async def read(self, _limit):
            raise AssertionError("Foreign FIR must be rejected before reading the image")

    with pytest.raises(HTTPException) as denied:
        asyncio.run(main.fingerprint_enroll(name="Synthetic Person", fir_id="SYNTH-FIR",
                                            file=UnreadFile(), current_user={"role": "supervisor", "jurisdiction": "Central District"}))
    assert denied.value.status_code == 404


def test_officer_directory_query_is_limited_to_the_supervisors_district(monkeypatch):
    import case_lifecycle_api

    monkeypatch.setattr(case_lifecycle_api, "oidc_enabled", lambda: False)
    cursor = MagicMock()
    cursor.fetchall.return_value = []
    context = MagicMock()
    context.__enter__.return_value = cursor
    monkeypatch.setattr(case_lifecycle_api, "get_cursor", lambda: context)
    result = asyncio.run(case_lifecycle_api.officers(case_id=None,
                         current_user={"role": "supervisor", "jurisdiction": "Central District"}))
    assert result["officers"] == []
    sql, params = cursor.execute.call_args.args
    assert "role = 'supervisor' OR" not in sql
    assert params == ("Central District", "Central District")
