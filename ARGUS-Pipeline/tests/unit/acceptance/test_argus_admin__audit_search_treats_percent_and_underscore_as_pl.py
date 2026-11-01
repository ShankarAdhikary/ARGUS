"""ARGUS-ADMIN: Audit search treats percent and underscore as plain text"""


def test_audit_search_treats_percent_and_underscore_as_pl():
    import admin_reports_api as ar
    _, params = ar.build_audit_filter(q="50%_off")
    assert params[0] == "%50\\%\\_off%"
