from typing import Any

from backend.config import monitoring
from backend.config.settings import Settings
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.httpx import HttpxIntegration


def test_sentry_is_disabled_without_dsn(monkeypatch: Any) -> None:
    def unexpected_init(**_kwargs: Any) -> None:
        raise AssertionError("Sentry should stay disabled")

    monkeypatch.setattr(monitoring.sentry_sdk, "init", unexpected_init)
    monitoring.configure_sentry(Settings(_env_file=None, sentry_dsn=""))


def test_sentry_configuration_keeps_request_data_out_of_events(monkeypatch: Any) -> None:
    options: dict[str, Any] = {}
    monkeypatch.setattr(monitoring.sentry_sdk, "init", lambda **kwargs: options.update(kwargs))

    monitoring.configure_sentry(
        Settings(
            _env_file=None,
            sentry_dsn="https://public@example.invalid/1",
            sentry_traces_sample_rate=0.2,
            sentry_release="abc123",
        )
    )

    assert options["traces_sample_rate"] == 0.2
    assert options["release"] == "abc123"
    assert options["send_default_pii"] is False
    assert options["max_request_body_size"] == "never"
    assert options["include_local_variables"] is False
    assert options["enable_logs"] is False
    assert options["auto_session_tracking"] is False
    assert options["send_client_reports"] is False
    assert any(isinstance(item, FastApiIntegration) for item in options["integrations"])
    assert any(isinstance(item, CeleryIntegration) for item in options["integrations"])
    assert any(isinstance(item, HttpxIntegration) for item in options["disabled_integrations"])
    scrubbed = options["before_send"](
        {
            "request": {
                "url": "https://api.example.test/orders?secret=hidden",
                "query_string": "secret=hidden",
                "headers": {"authorization": "secret"},
            },
            "spans": [{"data": {"url": "https://api.example.test/path?key=hidden"}}],
        },
        {},
    )
    assert scrubbed["request"] == {"url": "https://api.example.test/orders"}
    assert scrubbed["spans"][0]["data"]["url"] == "https://api.example.test/path"
