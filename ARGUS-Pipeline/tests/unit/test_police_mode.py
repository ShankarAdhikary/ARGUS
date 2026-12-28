"""Pilot mode must keep case extraction offline and reject published credentials."""

import socket
import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import config
import demo_guard
import delivery
import text_extraction
import platform_api
from indic_text import extract_legal_sections


@pytest.mark.parametrize("provider", ["groq", "gemini"])
def test_case_processing_attempts_no_outbound_connection_with_cloud_keys(monkeypatch, provider):
    monkeypatch.setattr(text_extraction, "POLICE_MODE", True)
    monkeypatch.setattr(text_extraction, "LLM_PROVIDER", provider)
    monkeypatch.setattr(text_extraction, "GROQ_API_KEY", "synthetic-test-key")
    monkeypatch.setattr(text_extraction, "GEMINI_API_KEY", "synthetic-test-key")

    def forbidden(*args, **kwargs):
        raise AssertionError("case processing attempted an outbound network connection")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    assert text_extraction.active_provider() is None
    result = text_extraction.extract_candidates("Accused: Ramesh Kumar used 9876543210. IPC 420.")
    sections = extract_legal_sections("Accused: Ramesh Kumar used 9876543210. IPC 420.")
    assert result.extraction_method == "regex_fallback"
    assert any(e.type == "person" for e in result.entities)
    assert sections[0]["section"] == "420"


def test_police_mode_rejects_demo_seeding_even_in_development(monkeypatch):
    monkeypatch.setattr(config, "POLICE_MODE", True)
    monkeypatch.setenv("SEED_DEMO_USERS", "true")
    with pytest.raises(RuntimeError, match="SEED_DEMO_USERS"):
        config.assert_police_safe()
    monkeypatch.setenv("SEED_DEMO_USERS", "false")
    config.assert_police_safe()


def test_police_mode_checks_existing_demo_passwords_even_with_sso(monkeypatch):
    monkeypatch.setattr(config, "POLICE_MODE", True)
    monkeypatch.setattr(config, "_DEV_MODE", True)
    monkeypatch.setattr(config, "KEYCLOAK_URL", "https://synthetic-sso.example")
    monkeypatch.setattr(demo_guard, "find_in_database", lambda: ["synthetic-user"])
    with pytest.raises(RuntimeError, match="synthetic-user"):
        demo_guard.assert_no_demo_credentials()


def test_police_mode_blocks_notification_delivery(monkeypatch):
    monkeypatch.setattr(config, "POLICE_MODE", True)
    monkeypatch.setattr(config, "SMTP_HOST", "synthetic-smtp.example")
    monkeypatch.setattr(config, "SMS_WEBHOOK_URL", "https://synthetic-sms.example")
    assert not delivery.email_configured() and not delivery.sms_configured()
    with pytest.raises(RuntimeError, match="police mode"):
        delivery.send_email("synthetic@example", "test", "test")
    with pytest.raises(RuntimeError, match="police mode"):
        delivery.send_sms("0000000000", "test")


def test_police_mode_login_fails_closed_if_lockout_store_is_unavailable(monkeypatch):
    monkeypatch.setattr(config, "POLICE_MODE", True)
    monkeypatch.setattr(platform_api, "_login_redis", MagicMock(get=MagicMock(side_effect=ConnectionError("synthetic outage"))))
    with pytest.raises(HTTPException) as error:
        asyncio.run(platform_api.login(platform_api.LoginRequest(employee_id="synthetic-user", password="wrong")))
    assert error.value.status_code == 503


def test_login_lockout_stops_password_checks(monkeypatch):
    monkeypatch.setattr(platform_api, "_login_redis", MagicMock(get=MagicMock(return_value=str(config.LOGIN_MAX_FAILURES))))
    monkeypatch.setattr(platform_api, "log_action", MagicMock())
    with pytest.raises(HTTPException) as error:
        asyncio.run(platform_api.login(platform_api.LoginRequest(employee_id="synthetic-user", password="wrong")))
    assert error.value.status_code == 429
