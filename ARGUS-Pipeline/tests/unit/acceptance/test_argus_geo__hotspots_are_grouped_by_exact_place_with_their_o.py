"""ARGUS-GEO: Hotspots are grouped by exact place with their offence types"""


def test_hotspots_are_grouped_by_exact_place_with_their_o():
    import datetime, geo_risk
    rows = [
        {"lat": 28.6139, "lon": 77.2090, "station": "Connaught Place", "jurisdiction": "Central", "filed_on": datetime.date(2026, 9, 1), "offense_categories": ["STALKING"], "geocode_level": "station"},
        {"lat": 28.61392, "lon": 77.20904, "station": "Connaught Place", "jurisdiction": "Central", "filed_on": datetime.date(2026, 9, 5), "offense_categories": ["STALKING", "HARASSMENT"], "geocode_level": "station"},
    ]
    out = geo_risk.hotspot_points(rows, "WOMEN_SAFETY")
    assert len(out["places"]) == 1 and out["places"][0]["count"] == 2 and out["places"][0]["types"][0]["type"] == "STALKING"
