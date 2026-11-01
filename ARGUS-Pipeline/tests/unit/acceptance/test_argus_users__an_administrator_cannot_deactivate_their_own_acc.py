"""ARGUS-USERS: An administrator cannot deactivate their own account"""


def test_an_administrator_cannot_deactivate_their_own_acc():
    import user_admin_api as ua
    from fastapi import HTTPException
    actor = {"user_id": "a1", "role": "admin"}
    target = {"user_id": "a1", "role": "admin", "jurisdiction": "National", "active": True, "employee_id": "ADM1", "full_name": "Admin One"}
    try:
        ua.check_user_change(actor, target, ua.UserPatch(active=False), other_active_admins=2)
        raise AssertionError("self-deactivation was allowed")
    except HTTPException as e:
        assert e.status_code in (400, 403, 409, 422)
