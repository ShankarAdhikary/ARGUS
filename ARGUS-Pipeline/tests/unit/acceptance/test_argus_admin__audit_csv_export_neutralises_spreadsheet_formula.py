"""ARGUS-ADMIN: Audit CSV export neutralises spreadsheet formulas"""


def test_audit_csv_export_neutralises_spreadsheet_formula():
    import admin_reports_api as ar
    out = ar.to_csv([{"user": "=cmd|' /C calc'!A0", "action": "x"}, {"user": "+1", "action": "y"}])
    assert "'=cmd" in out.replace('"', "") and "'+1" in out.replace('"', "")
