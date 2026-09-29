from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from backend.apps.admin import auth as admin_auth_module
from backend.config.database import get_pool
from fastapi.testclient import TestClient

SUBSCRIBER_ID = UUID("70000000-0000-0000-0000-000000000001")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def configure_test_app(monkeypatch: Any, pool: object, *, admin: bool = False) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    if admin:
        app.dependency_overrides[admin_auth_module.admin_auth] = lambda: (
            admin_auth_module.AdminUser(id=ADMIN_ID, username="admin@mail.com", token_version=1)
        )
    app.dependency_overrides[get_pool] = lambda: pool
    return app


class SubscribePool:
    def __init__(self) -> None:
        self.emails: list[str] = []

    async def execute(self, query: str, *args: object) -> str:
        assert "INSERT INTO newsletter_subscribers" in query
        assert "ON CONFLICT (email) DO NOTHING" in query
        self.emails.append(str(args[0]))
        return "INSERT 0 1"


class ListSubscribersPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        assert query == "SELECT count(*) AS total FROM newsletter_subscribers"
        assert args == ()
        return {"total": 11}

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "ORDER BY created_at DESC, id DESC" in query
        assert args == (10, 10)
        return [{"id": SUBSCRIBER_ID, "email": "jane@example.com", "created_at": NOW}]


def test_public_can_subscribe_with_email_and_repeat_request(monkeypatch: Any) -> None:
    pool = SubscribePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            first = client.post("/api/v1/newsletters/subscribe", json={"email": "Jane@EXAMPLE.COM"})
            second = client.post(
                "/api/v1/newsletters/subscribe", json={"email": "jane@example.com"}
            )
    finally:
        app.dependency_overrides.clear()

    assert first.status_code == 204
    assert second.status_code == 204
    assert pool.emails == ["jane@example.com", "jane@example.com"]


def test_public_subscription_rejects_invalid_email(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, SubscribePool())

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/newsletters/subscribe", json={"email": "invalid"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_admin_lists_subscribers(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, ListSubscribersPool(), admin=True)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/newsletters/subscribers?page=2&limit=10")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": str(SUBSCRIBER_ID),
                "email": "jane@example.com",
                "created_at": NOW.isoformat().replace("+00:00", "Z"),
            }
        ],
        "total": 11,
        "page": 2,
        "limit": 10,
        "total_pages": 2,
    }


def test_admin_listing_requires_authentication(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, object())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/newsletters/subscribers")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
