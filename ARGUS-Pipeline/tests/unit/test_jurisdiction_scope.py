"""A role alone never grants cross-district case access."""

import pytest

from request_context import may_cross_jurisdiction
from fastapi import HTTPException
from main import _assert_job_scope


@pytest.mark.parametrize("role", ["admin", "supervisor", "analyst"])
def test_district_assigned_privileged_role_is_scoped(role):
    assert not may_cross_jurisdiction({"role": role, "jurisdiction": "Central District"})
    assert may_cross_jurisdiction({"role": role, "jurisdiction": "State HQ"})
    assert may_cross_jurisdiction({"role": role, "jurisdiction": "National"})


def test_missing_jurisdiction_never_grants_cross_district_access():
    assert not may_cross_jurisdiction({"role": "admin", "jurisdiction": ""})
    assert not may_cross_jurisdiction({"role": "admin"})


def test_job_status_and_retry_reject_foreign_and_legacy_jobs_for_district_users():
    central = {"role": "supervisor", "jurisdiction": "Central District"}
    for job in ({"jurisdiction": "Harbor Division"}, {}):
        with pytest.raises(HTTPException) as denied:
            _assert_job_scope(job, central)
        assert denied.value.status_code == 404
    _assert_job_scope({"jurisdiction": "Central District"}, central)
    _assert_job_scope({}, {"role": "admin", "jurisdiction": "State HQ"})
