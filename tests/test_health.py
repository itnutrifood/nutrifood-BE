import logging
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def test_health(monkeypatch: Any) -> None:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_versioned_status_routes(monkeypatch: Any) -> None:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)

    with TestClient(app) as client:
        v1_response = client.get("/api/v1/status")
        v2_response = client.get("/api/v2/status")

    assert v1_response.status_code == 200
    assert v1_response.json() == {"status": "ok", "version": "v1"}
    assert v2_response.status_code == 200
    assert v2_response.json() == {"status": "ok", "version": "v2"}


def test_request_log_uses_route_template_and_returns_correlation_id(
    monkeypatch: Any, caplog: Any
) -> None:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    with TestClient(app) as client:
        with caplog.at_level(logging.INFO):
            response = client.get("/api/v1/status?secret=do-not-log")

    assert response.status_code == 200
    assert len(response.headers["x-request-id"]) == 32
    summaries = [
        record for record in caplog.records if record.name == "backend.config.request_logging"
    ]
    assert len(summaries) == 1
    assert summaries[0].http_route == "/api/v1/status"
    assert summaries[0].http_status == 200
    assert "do-not-log" not in summaries[0].getMessage()


def test_request_log_replaces_nested_path_parameters(monkeypatch: Any, caplog: Any) -> None:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    with TestClient(app) as client:
        with caplog.at_level(logging.INFO):
            response = client.get("/api/v1/EN-US/categories/not-a-uuid")

    assert response.status_code == 422
    summaries = [
        record for record in caplog.records if record.name == "backend.config.request_logging"
    ]
    assert len(summaries) == 1
    assert summaries[0].http_route == "/api/v1/{locale}/categories/{category_id}"


def test_unhandled_error_response_includes_request_id() -> None:
    from backend.config.exception_handlers import register_exception_handlers
    from backend.config.request_logging import RequestLoggingMiddleware

    local_app = FastAPI(debug=False)
    local_app.add_middleware(RequestLoggingMiddleware)
    register_exception_handlers(local_app)

    @local_app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("test failure")

    with TestClient(local_app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert len(response.headers["x-request-id"]) == 32


def test_swagger_ui_persists_authorization(monkeypatch: Any) -> None:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)

    with TestClient(app) as client:
        response = client.get("/docs")

    assert response.status_code == 200
    assert '"persistAuthorization": true' in response.text


def test_cors_preflight_allows_configured_origin(monkeypatch: Any) -> None:
    from backend.config import database
    from backend.config.asgi import app, settings

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    origin = settings.cors_origins[0]

    with TestClient(app) as client:
        response = client.options(
            "/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            },
        )
        actual_response = client.get("/health", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
    assert "x-request-id" in actual_response.headers["access-control-expose-headers"].lower()
