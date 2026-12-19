import logging
from typing import Any, cast
from urllib.parse import urlsplit, urlunsplit

import sentry_sdk
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.httpx import HttpxIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.types import Event

from backend.config.settings import Settings


def _without_query(value: object) -> object:
    if not isinstance(value, str):
        return value
    parts = urlsplit(value)
    if not parts.scheme or not parts.netloc:
        return value
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _scrub_urls(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: _without_query(item) if "url" in str(key).lower() else _scrub_urls(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub_urls(item) for item in value]
    return value


def _scrub_event(event: Event, _hint: dict[str, Any]) -> Event:
    scrubbed = cast(dict[str, Any], _scrub_urls(event))
    request = scrubbed.get("request")
    if isinstance(request, dict):
        request.pop("query_string", None)
        request.pop("data", None)
        request.pop("cookies", None)
        request.pop("headers", None)
    return cast(Event, scrubbed)


def configure_sentry(settings: Settings) -> None:
    if not settings.sentry_dsn.strip():
        return

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=settings.sentry_release or None,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
        enable_logs=False,
        auto_session_tracking=False,
        send_client_reports=False,
        integrations=[
            FastApiIntegration(),
            CeleryIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=None),
        ],
        disabled_integrations=[HttpxIntegration()],
        before_send=_scrub_event,
        before_send_transaction=_scrub_event,
    )
