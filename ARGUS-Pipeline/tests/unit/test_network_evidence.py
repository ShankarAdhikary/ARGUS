"""Relationship evidence is returned only after the path passes district scope."""

import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import main
import network_api


def test_path_returns_source_coordinates_after_scope_check(monkeypatch):
    edge = {"id": "synthetic-edge", "source": "person:Synthetic A", "target": "fir:SYN-1",
            "label": "LINKED_TO_FIR", "direct": True, "source_record_id": "SYN-1",
            "source_file_id": "raw/synthetic.json", "source_line": 7, "confidence": 0.8}
    row = {"raw_nodes": [{"label": "Suspect", "id": "Synthetic A"}, {"label": "FIR", "id": "SYN-1"}],
           "nodes": [{"id": "person:Synthetic A"}, {"id": "fir:SYN-1"}], "edges": [edge]}
    session = MagicMock()
    session.run.return_value.single.return_value = row
    driver = MagicMock()
    driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(main, "neo4j_driver", driver)
    monkeypatch.setattr(main, "node_in_scope", lambda *_: True)
    monkeypatch.setattr(main, "path_in_scope", lambda *_: True)
    monkeypatch.setattr(main, "enforce_case_access", lambda *_: None)
    monkeypatch.setattr(main, "log_action", lambda *_args, **_kwargs: None)
    result = asyncio.run(network_api.get_network_path("Synthetic A", "SYN-1", None, None,
                                                       {"role": "investigator", "jurisdiction": "Central District"}))
    assert result["edges"][0]["source_line"] == 7
    assert "source_line: r.source_line" in session.run.call_args.args[0]


def test_foreign_path_is_not_queried(monkeypatch):
    session = MagicMock()
    driver = MagicMock()
    driver.session.return_value.__enter__.return_value = session
    monkeypatch.setattr(main, "neo4j_driver", driver)
    monkeypatch.setattr(main, "node_in_scope", lambda *_: False)
    monkeypatch.setattr(main, "enforce_case_access", lambda *_: None)
    monkeypatch.setattr(main, "log_action", lambda *_args, **_kwargs: None)
    with pytest.raises(HTTPException) as denied:
        asyncio.run(network_api.get_network_path("Synthetic A", "Foreign FIR", None, None,
                                                 {"role": "investigator", "jurisdiction": "Central District"}))
    assert denied.value.status_code == 404 and not session.run.called
