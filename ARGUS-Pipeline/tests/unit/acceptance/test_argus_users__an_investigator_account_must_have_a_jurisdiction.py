"""ARGUS-USERS: An investigator account must have a jurisdiction"""


def test_an_investigator_account_must_have_a_jurisdiction():
    import user_admin_api as ua
    from fastapi import HTTPException
    actor = {"user_id": "a2", "role": "admin"}
    target = {"user_id": "u9", "role": "analyst", "jurisdiction": "", "active": True, "employee_id": "ANL9", "full_name": "An Analyst"}
    try:
        ua.check_user_change(actor, target, ua.UserPatch(role="investigator"), other_active_admins=2)
        raise AssertionError("an unscoped investigator was created")
    except HTTPException as e:
        assert e.status_code in (400, 422)
