"""ARGUS-GEO: A FIR without section numbers still gets an offence type"""


def test_a_fir_without_section_numbers_still_gets_an_offe():
    import geo_store
    assert geo_store.categories_for({"network": "narcotics"}, []) == ["NARCOTICS"]
    assert geo_store.categories_for({"network": "narcotics"}, ["STALKING"]) == ["STALKING"]
