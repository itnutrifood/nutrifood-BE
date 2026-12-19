from typing import Any

import pytest
from backend.config.settings import Settings, get_settings
from fastapi.testclient import TestClient

SUPPORT_ENV_VARS = ("SUPPORT_PHONE", "SUPPORT_EMAIL", "SUPPORT_HOURS")


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def clear_support_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SUPPORT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def request_support(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            return client.get("/api/v1/support")
    finally:
        app.dependency_overrides.clear()


def test_support_settings_are_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPPORT_PHONE", "+37410000000")
    monkeypatch.setenv("SUPPORT_EMAIL", "support@example.com")
    monkeypatch.setenv("SUPPORT_HOURS", "Mon-Fri, 09:00-18:00")

    settings = Settings(_env_file=None)

    assert settings.support_phone == "+37410000000"
    assert settings.support_email == "support@example.com"
    assert settings.support_hours == "Mon-Fri, 09:00-18:00"


def test_support_returns_configured_contact_details(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_support_env(monkeypatch)
    settings = Settings(
        _env_file=None,
        support_phone="+37410000000",
        support_email="support@example.com",
        support_hours=" Mon-Fri, 09:00-18:00 ",
    )

    response = request_support(monkeypatch, settings)

    assert response.status_code == 200
    assert response.json() == {
        "phone": "+37410000000",
        "email": "support@example.com",
        "hours": "Mon-Fri, 09:00-18:00",
    }


def test_support_returns_nulls_when_settings_are_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_support_env(monkeypatch)
    settings = Settings(_env_file=None)

    response = request_support(monkeypatch, settings)

    assert response.status_code == 200
    assert response.json() == {"phone": None, "email": None, "hours": None}


def test_support_treats_blank_settings_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_support_env(monkeypatch)
    monkeypatch.setenv("SUPPORT_PHONE", "")
    monkeypatch.setenv("SUPPORT_EMAIL", "   ")
    monkeypatch.setenv("SUPPORT_HOURS", "Daily, 10:00-20:00")
    settings = Settings(_env_file=None)

    response = request_support(monkeypatch, settings)

    assert response.status_code == 200
    assert response.json() == {"phone": None, "email": None, "hours": "Daily, 10:00-20:00"}
