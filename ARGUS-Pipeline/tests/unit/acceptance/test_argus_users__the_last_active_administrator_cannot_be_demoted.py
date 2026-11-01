"""ARGUS-USERS: The last active administrator cannot be demoted"""


def test_the_last_active_administrator_cannot_be_demoted():
    import user_admin_api as ua
    from fastapi import HTTPException
    actor = {"user_id": "a2", "role": "admin"}
    target = {"user_id": "a1", "role": "admin", "jurisdiction": "National", "active": True, "employee_id": "ADM1", "full_name": "Admin One"}
    try:
        ua.check_user_change(actor, target, ua.UserPatch(role="analyst"), other_active_admins=0)
        raise AssertionError("the last admin was demoted")
    except HTTPException as e:
        assert e.status_code in (400, 403, 409, 422)
