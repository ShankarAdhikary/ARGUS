"""Police deployment must refuse MFA attempts when its shared limiter is unavailable."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import platform_api


def test_mfa_limiter_read_failure_is_closed_in_police_mode(monkeypatch):
    limiter = MagicMock()
    limiter.get.side_effect = ConnectionError("Redis unavailable")
    monkeypatch.setattr(platform_api, "_login_redis", limiter)
    monkeypatch.setattr(platform_api.config, "POLICE_MODE", True)

    with pytest.raises(HTTPException) as error:
        platform_api._mfa_guard({"employee_id": "officer"})

    assert error.value.status_code == 503


def test_mfa_limiter_write_failure_is_closed_in_police_mode(monkeypatch):
    limiter = MagicMock()
    limiter.incr.side_effect = ConnectionError("Redis unavailable")
    monkeypatch.setattr(platform_api, "_login_redis", limiter)
    monkeypatch.setattr(platform_api.config, "POLICE_MODE", True)

    with pytest.raises(HTTPException) as error:
        platform_api._mfa_failed({"employee_id": "officer"}, "mfa:officer")

    assert error.value.status_code == 503
