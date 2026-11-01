"""ARGUS-GEO: A district-centre location is marked approximate"""


def test_a_district_centre_location_is_marked_approximate():
    import geo_risk
    rows = [{"lat": 28.5, "lon": 77.3, "station": None, "jurisdiction": "East", "filed_on": None, "offense_categories": ["ASSAULT"], "geocode_level": "district"}]
    place = geo_risk.hotspot_points(rows)["places"][0]
    assert place["precision"] == "district" and "approximate" in place["precision_note"]
