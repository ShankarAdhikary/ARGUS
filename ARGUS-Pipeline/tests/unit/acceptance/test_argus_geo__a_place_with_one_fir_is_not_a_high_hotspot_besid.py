"""ARGUS-GEO: A place with one FIR is not a high hotspot beside a busy place"""


def test_a_place_with_one_fir_is_not_a_high_hotspot_besid():
    import geo_risk
    assert geo_risk.tier_for(1, [9, 1, 1, 1]) == "low"
    assert geo_risk.tier_for(1, [5, 1, 1, 1, 1, 1, 1, 1]) == "low"   # many single-FIR places: the top-15% cut falls on 1, which must still not be "high"
    assert geo_risk.tier_for(1, [1, 1, 1]) == "high"                  # but when every place has one FIR there is nothing to separate
    assert geo_risk.tier_for(9, [9, 5, 1, 1, 1, 1]) == "high"
