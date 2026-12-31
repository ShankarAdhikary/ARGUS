"""Phase 4: geocoder, KDE hotspots, risk diffusion and their endpoints."""

import random
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import geo_api
import geo_risk
import platform_api as pa
from tests.unit.test_platform_critical_path import _auth_headers


from tests.unit.real_libs import real_libs as real_scipy


def test_geocode_station_district_and_text():
    assert geo_risk.geocode(station="Saket Police Station")["level"] == "station"
    pune = geo_risk.geocode(district="Pune")
    assert pune["level"] == "district" and 18 < pune["lat"] < 19 and 73 < pune["lon"] < 75
    assert geo_risk.geocode(text="Incident reported at Hauz Khas Police Station last night")["place"] == "Hauz Khas Police Station"
    assert geo_risk.geocode(station="Nowhere PS", text="nothing here") is None


def test_geocode_record_explicit_point_wins_and_bad_values_ignored():
    assert geo_risk.geocode_record({"lat": 28.6, "lon": 77.2, "station": "Saket Police Station"})["level"] == "point"
    assert geo_risk.geocode_record({"lat": 999, "lon": 77.2, "station": "Saket Police Station"})["level"] == "station"


def test_hotspots_levels_are_nested():
    random.seed(3)
    pts = [(28.6 + random.gauss(0, 0.02), 77.2 + random.gauss(0, 0.02)) for _ in range(40)]
    with real_scipy():
        fc = geo_risk.hotspots(pts, category="WOMEN_SAFETY")
    levels = {f["properties"]["level"]: f["properties"]["cells"] for f in fc["features"]}
    assert set(levels) == {"high", "medium", "low"} and levels["high"] < levels["medium"] < levels["low"]
    assert fc["features"][0]["geometry"]["type"] == "MultiPolygon" and "verify before use" in fc["properties"]["label"]


def test_hotspots_need_enough_points():
    with real_scipy():
        assert geo_risk.hotspots([(28.6, 77.2)] * 5)["features"] == []
        assert "collinear" in geo_risk.hotspots([(28.6, 77.2), (28.7, 77.3), (28.8, 77.4)])["properties"]["reason"]


def test_diffusion_formula_and_ranking():
    out = geo_risk.diffuse_risk("A", {"A": 80, "B": 10, "C": 0}, {"B": 2, "C": 1, "D": 0}, 4, decay=0.5, adjacent={"B"})
    b = next(r for r in out if r["jurisdiction"] == "B")
    assert b["score"] == 20.0                                    # 80 * 2/4 * 0.5
    c = next(r for r in out if r["jurisdiction"] == "C")
    assert c["score"] == 5.0 and not c["geographic_neighbour"]  # 80 * 1/4 * (0.5 * 0.5)
    assert [r["jurisdiction"] for r in out] == ["B", "C"]       # D shares nothing
    assert geo_risk.diffuse_risk("A", {"A": 80}, {"B": 1}, 0) == []
    assert len(geo_risk.diffuse_risk("A", {"A": 1}, {str(i): 1 for i in range(9)}, 9, top=5)) == 5


def test_jurisdiction_risk_blend():
    g = {"suspects": {"J1": {"a"}, "J2": {"b"}}, "ws_firs": {"J1": {"f1", "f2"}, "J2": {"f3"}}, "wsrs": {"J1": [80.0], "J2": []}}
    r = geo_api.jurisdiction_risk(g)
    assert r["J1"] == 90.0 and r["J2"] == 25.0


@pytest.fixture
def client():
    import main
    return TestClient(main.app)


def test_hotspots_endpoint_scopes_and_labels(monkeypatch, client):
    captured = {}
    monkeypatch.setattr(geo_api, "_fir_points", lambda cat, scope: captured.update(cat=cat, scope=scope) or [(1.0, 1.0)])
    monkeypatch.setattr(geo_risk, "hotspots", lambda pts, g, pad, cat: {"type": "FeatureCollection", "features": [], "properties": {"category": cat}})
    monkeypatch.setattr(pa, "log_action", MagicMock())
    r = client.get("/api/v1/analytics/hotspots", headers=_auth_headers("investigator"))
    assert r.status_code == 200 and captured == {"cat": "WOMEN_SAFETY", "scope": "Test"}
    assert "explanation" in r.json()["properties"]
    assert client.get("/api/v1/analytics/hotspots", params={"category": "x; DROP"}, headers=_auth_headers("investigator")).status_code == 422


def test_forecast_requires_cross_jurisdiction_role(monkeypatch, client):
    monkeypatch.setattr(pa, "log_action", MagicMock())
    monkeypatch.setattr(geo_api, "_forecast", lambda j, d, t: {"found": True, "source_risk": 50.0, "suspects_in_source": 3, "forecast": [{"jurisdiction": "B", "score": 10}]})
    assert client.get("/api/v1/analytics/risk-forecast", params={"jurisdiction": "A"}, headers=_auth_headers("investigator")).status_code == 403
    r = client.get("/api/v1/analytics/risk-forecast", params={"jurisdiction": "A"}, headers=_auth_headers("analyst"))
    assert r.status_code == 200 and r.json()["forecast"][0]["jurisdiction"] == "B"
    monkeypatch.setattr(geo_api, "_forecast", lambda j, d, t: {"found": False})
    assert client.get("/api/v1/analytics/risk-forecast", params={"jurisdiction": "Z"}, headers=_auth_headers("admin")).status_code == 404


def test_hotspot_points_group_by_exact_place_and_describe_types():
    import datetime
    import geo_risk
    rows = [
        {"lat": 28.6139, "lon": 77.2090, "station": "Connaught Place", "jurisdiction": "Central", "filed_on": datetime.date(2026, 9, 1), "offense_categories": ["STALKING"], "geocode_level": "station"},
        {"lat": 28.61392, "lon": 77.20904, "station": "Connaught Place", "jurisdiction": "Central", "filed_on": datetime.date(2026, 9, 5), "offense_categories": ["STALKING", "HARASSMENT"], "geocode_level": "station"},
        {"lat": 28.5355, "lon": 77.3910, "station": "Noida Sector 20", "jurisdiction": "East", "filed_on": None, "offense_categories": ["ASSAULT"], "geocode_level": "district"},
    ]
    out = geo_risk.hotspot_points(rows, "WOMEN_SAFETY")
    top = out["places"][0]
    assert top["count"] == 2 and top["name"] == "Connaught Place" and top["latest"] == "2026-09-05"
    assert top["types"][0] == {"type": "STALKING", "count": 2} and top["precision"] == "station"
    assert out["places"][1]["precision"] == "district" and "approximate" in out["places"][1]["precision_note"]
    assert out["properties"]["firs"] == 3 and out["properties"]["places"] == 2
    assert top["tier"] == "high" and out["places"][1]["tier"] == "low"


def test_tier_rules():
    import geo_risk
    assert geo_risk.tier_for(1, [1, 1, 1]) == "low"           # a single report is not high activity
    assert geo_risk.tier_for(1, [9, 1, 1, 1]) == "low"         # a single FIR is not a hotspot next to a busy place
    assert geo_risk.tier_for(9, [9, 5, 1, 1, 1, 1]) == "high"
    assert geo_risk.tier_for(0, []) == "low"


def test_map_type_falls_back_to_crime_network_when_no_sections():
    import geo_store
    assert geo_store.categories_for({"network": "narcotics"}, []) == ["NARCOTICS"]
    assert geo_store.categories_for({"network": "narcotics"}, ["STALKING"]) == ["STALKING"]
    assert geo_store.categories_for({"network": "मादक"}, []) == []
    assert geo_store.categories_for({}, []) == []


def test_all_geocoded_firs_filter_keeps_jurisdiction_scope(monkeypatch):
    from contextlib import contextmanager
    import geo_store

    class Cursor:
        def __init__(self):
            self.calls = []

        def execute(self, sql, params):
            self.calls.append((sql, params))

        def fetchall(self):
            return []

        def fetchone(self):
            return {"n": 1 if len(self.calls) == 1 else 0}

    cursor = Cursor()

    @contextmanager
    def get_cursor():
        yield cursor

    monkeypatch.setattr(geo_store, "get_cursor", get_cursor)
    assert geo_store.category_counts("Central District")[0] == {"category": "ALL", "count": 1}
    assert geo_store.hotspot_rows("ALL", "Central District") == []
    assert "%(cat)s = 'ALL'" in cursor.calls[-1][0]
    assert cursor.calls[-1][1]["scope"] == "Central District"
