from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from backend.apps.admin import auth as admin_auth_module
from backend.config.database import get_pool
from fastapi.testclient import TestClient

MESSAGE_ID = UUID("60000000-0000-0000-0000-000000000001")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def contact_message_record(
    *,
    status: str = "unread",
    topic: str = "general",
    company: str | None = None,
    phone: str | None = None,
) -> dict[str, object]:
    return {
        "id": MESSAGE_ID,
        "name": "Jane Doe",
        "email": "jane@example.com",
        "subject": "Delivery question",
        "message": "Can I change my delivery day?",
        "topic": topic,
        "company": company,
        "phone": phone,
        "status": status,
        "created_at": NOW,
        "updated_at": NOW,
    }


def configure_test_app(monkeypatch: Any, pool: object, *, admin: bool = False) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    if admin:
        app.dependency_overrides[admin_auth_module.admin_auth] = lambda: (
            admin_auth_module.AdminUser(
                id=ADMIN_ID,
                username="admin@mail.com",
                token_version=1,
            )
        )
    app.dependency_overrides[get_pool] = lambda: pool
    return app


class CreateContactMessagePool:
    def __init__(self) -> None:
        self.insert_args: tuple[object, ...] | None = None

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "INSERT INTO contact_messages" in query
        assert "VALUES ($1, $2, $3, $4, $5, $6, $7)" in query
        self.insert_args = args
        return {
            **contact_message_record(
                topic=str(args[4]),
                company=str(args[5]) if args[5] is not None else None,
                phone=str(args[6]) if args[6] is not None else None,
            ),
            "name": str(args[0]),
            "email": str(args[1]),
            "subject": str(args[2]),
            "message": str(args[3]),
        }


class ListContactMessagesPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "SELECT count(*) AS total FROM contact_messages" in query
        assert args == ("unread",)
        return {"total": 12}

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "status = $1::contact_message_status" in query
        assert "ORDER BY created_at DESC, id DESC" in query
        assert args == ("unread", 10, 10)
        return [contact_message_record()]


class ListContactMessagesByTopicPool:
    def __init__(self, *, with_status: bool) -> None:
        self.with_status = with_status

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "SELECT count(*) AS total FROM contact_messages" in query
        if self.with_status:
            assert "WHERE status = $1::contact_message_status AND topic = $2" in query
            assert args == ("unread", "corporate_quote")
        else:
            assert "WHERE topic = $1" in query
            assert "status =" not in query
            assert args == ("corporate_quote",)
        return {"total": 1}

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if self.with_status:
            assert "WHERE status = $1::contact_message_status AND topic = $2" in query
            assert "LIMIT $3" in query
            assert "OFFSET $4" in query
            assert args == ("unread", "corporate_quote", 100, 0)
        else:
            assert "WHERE topic = $1" in query
            assert "LIMIT $2" in query
            assert "OFFSET $3" in query
            assert args == ("corporate_quote", 100, 0)
        return [
            contact_message_record(
                topic="corporate_quote",
                company="Acme LLC",
                phone="+37491234567",
            )
        ]


class UpdateContactMessagePool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "UPDATE contact_messages" in query
        assert args == ("read", MESSAGE_ID)
        return contact_message_record(status="read")


def test_contact_message_is_stored_as_unread(monkeypatch: Any) -> None:
    pool = CreateContactMessagePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/contact-us",
                json={
                    "name": " Jane Doe ",
                    "email": "Jane@EXAMPLE.COM",
                    "subject": " Delivery question ",
                    "message": " Can I change my delivery day? ",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["status"] == "unread"
    assert response.json()["topic"] == "general"
    assert response.json()["company"] is None
    assert response.json()["phone"] is None
    assert pool.insert_args == (
        "Jane Doe",
        "jane@example.com",
        "Delivery question",
        "Can I change my delivery day?",
        "general",
        None,
        None,
    )


def test_corporate_quote_request_stores_company_and_phone(monkeypatch: Any) -> None:
    pool = CreateContactMessagePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/contact-us",
                json={
                    "name": "Jane Doe",
                    "email": "jane@acme.example",
                    "subject": "Corporate wellness quote",
                    "message": "We have 40 employees.",
                    "topic": "corporate_quote",
                    "company": " Acme LLC ",
                    "phone": " +37491234567 ",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    payload = response.json()
    assert payload["topic"] == "corporate_quote"
    assert payload["company"] == "Acme LLC"
    assert payload["phone"] == "+37491234567"
    assert pool.insert_args == (
        "Jane Doe",
        "jane@acme.example",
        "Corporate wellness quote",
        "We have 40 employees.",
        "corporate_quote",
        "Acme LLC",
        "+37491234567",
    )


def test_contact_message_rejects_invalid_phone(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, object())

    try:
        with TestClient(app) as client:
            responses = [
                client.post(
                    "/api/v1/contact-us",
                    json={
                        "name": "Jane Doe",
                        "email": "jane@example.com",
                        "subject": "Corporate wellness quote",
                        "message": "We have 40 employees.",
                        "topic": "corporate_quote",
                        "phone": phone,
                    },
                )
                for phone in ("091234567", "+0123456789", "+374 91 234 567", "+1234567")
            ]
    finally:
        app.dependency_overrides.clear()

    assert [response.status_code for response in responses] == [422, 422, 422, 422]


def test_contact_message_rejects_unknown_topic_and_blank_company(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, object())
    base_payload = {
        "name": "Jane Doe",
        "email": "jane@example.com",
        "subject": "Delivery question",
        "message": "Can I change my delivery day?",
    }

    try:
        with TestClient(app) as client:
            unknown_topic = client.post(
                "/api/v1/contact-us",
                json={**base_payload, "topic": "sales"},
            )
            blank_company = client.post(
                "/api/v1/contact-us",
                json={**base_payload, "company": "   "},
            )
    finally:
        app.dependency_overrides.clear()

    assert unknown_topic.status_code == 422
    assert blank_company.status_code == 422


def test_contact_message_rejects_invalid_email(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, object())

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/contact-us",
                json={
                    "name": "Jane Doe",
                    "email": "not-an-email",
                    "subject": "Delivery question",
                    "message": "Can I change my delivery day?",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_admin_lists_unread_messages_newest_first(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, ListContactMessagesPool(), admin=True)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/contact-messages?status=unread&page=2&limit=10")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["total"] == 12
    assert response.json()["total_pages"] == 2
    assert response.json()["items"][0]["status"] == "unread"


def test_admin_filters_contact_messages_by_topic(monkeypatch: Any) -> None:
    app = configure_test_app(
        monkeypatch,
        ListContactMessagesByTopicPool(with_status=False),
        admin=True,
    )

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/contact-messages?topic=corporate_quote")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["topic"] == "corporate_quote"
    assert item["company"] == "Acme LLC"
    assert item["phone"] == "+37491234567"


def test_admin_combines_status_and_topic_filters(monkeypatch: Any) -> None:
    app = configure_test_app(
        monkeypatch,
        ListContactMessagesByTopicPool(with_status=True),
        admin=True,
    )

    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/admin/contact-messages?status=unread&topic=corporate_quote"
            )
            invalid = client.get("/api/v1/admin/contact-messages?topic=sales")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert invalid.status_code == 422


def test_admin_marks_contact_message_as_read(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, UpdateContactMessagePool(), admin=True)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/contact-messages/{MESSAGE_ID}",
                json={"status": "read"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == "read"
