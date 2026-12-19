from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.config.database import get_pool
from fastapi.testclient import TestClient

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
FIREBASE_UID = "firebase-user-uid"
USER_EMAIL = "jane@example.com"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
UPDATED_AT = datetime(2026, 2, 1, tzinfo=UTC)


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def current_user() -> UserIdentity:
    return UserIdentity(
        id=USER_ID,
        firebase_uid=FIREBASE_UID,
        first_name="Jane",
        last_name="Doe",
        email=USER_EMAIL,
        registration_provider="password",
        phone="+37491234567",
        birth_date=date(1990, 5, 17),
        gender="female",
        fitness_goal="build_muscle",
        sign_in_provider="password",
        roles=frozenset(),
        created_at=NOW,
        updated_at=NOW,
    )


def user_record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "id": USER_ID,
        "firebase_uid": FIREBASE_UID,
        "first_name": "Jane",
        "last_name": "Doe",
        "email": USER_EMAIL,
        "registration_provider": "password",
        "phone": None,
        "birth_date": None,
        "gender": None,
        "fitness_goal": None,
        "avatar_url": None,
        "is_active": True,
        "created_at": NOW,
        "updated_at": UPDATED_AT,
    }
    record.update(overrides)
    return record


class ProfileUpdatePool:
    def __init__(self) -> None:
        self.queries: list[tuple[str, tuple[object, ...]]] = []
        self.record = user_record()

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        assert "UPDATE users" in query
        assert "RETURNING" in query
        self.queries.append((query, args))
        set_clause = query.split("SET", 1)[1].split("WHERE", 1)[0]
        assignments = [assignment.strip() for assignment in set_clause.split(",")]
        for assignment in assignments:
            column, placeholder = (part.strip() for part in assignment.split("="))
            self.record[column] = args[int(placeholder.removeprefix("$")) - 1]
        assert f"WHERE id = ${len(args)}" in query
        assert args[-1] == USER_ID
        return self.record


def configure_test_app(monkeypatch: Any, pool: object, *, authenticated: bool = True) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_pool] = lambda: pool
    if authenticated:
        app.dependency_overrides[get_current_user] = current_user
    return app


def test_read_current_user_includes_profile_fields(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, object())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/accounts/me")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "id": str(USER_ID),
        "first_name": "Jane",
        "last_name": "Doe",
        "email": USER_EMAIL,
        "registration_provider": "password",
        "phone": "+37491234567",
        "birth_date": "1990-05-17",
        "gender": "female",
        "fitness_goal": "build_muscle",
        "avatar_url": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }


def test_patch_current_user_updates_only_provided_fields(monkeypatch: Any) -> None:
    pool = ProfileUpdatePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                "/api/v1/accounts/me",
                json={
                    "first_name": "  Janet ",
                    "phone": " +37491234567 ",
                    "birth_date": "1990-05-17",
                    "gender": "female",
                    "fitness_goal": "lose_weight",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "id": str(USER_ID),
        "first_name": "Janet",
        "last_name": "Doe",
        "email": USER_EMAIL,
        "registration_provider": "password",
        "phone": "+37491234567",
        "birth_date": "1990-05-17",
        "gender": "female",
        "fitness_goal": "lose_weight",
        "avatar_url": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-02-01T00:00:00Z",
    }
    assert len(pool.queries) == 1
    query, args = pool.queries[0]
    assert "last_name" not in query.split("SET", 1)[1].split("WHERE", 1)[0]
    assert args == (
        "Janet",
        "+37491234567",
        date(1990, 5, 17),
        "female",
        "lose_weight",
        USER_ID,
    )


def test_patch_current_user_can_clear_optional_fields(monkeypatch: Any) -> None:
    pool = ProfileUpdatePool()
    pool.record.update(
        phone="+37491234567",
        birth_date=date(1990, 5, 17),
        gender="other",
        fitness_goal="eat_healthier",
    )
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                "/api/v1/accounts/me",
                json={"phone": None, "birth_date": None, "gender": None, "fitness_goal": None},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["phone"] is None
    assert body["birth_date"] is None
    assert body["gender"] is None
    assert body["fitness_goal"] is None
    assert body["first_name"] == "Jane"
    _, args = pool.queries[0]
    assert args == (None, None, None, None, USER_ID)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({}, "At least one field must be provided"),
        ({"first_name": "   "}, "at least 1 character"),
        ({"last_name": ""}, "at least 1 character"),
        ({"first_name": "x" * 151}, "at most 150 characters"),
        ({"first_name": None}, "first_name cannot be null"),
        ({"last_name": None}, "last_name cannot be null"),
        ({"phone": "091234567"}, "String should match pattern"),
        ({"phone": "+0123456789"}, "String should match pattern"),
        ({"phone": "+374 91 234567"}, "String should match pattern"),
        ({"birth_date": "1899-12-31"}, "birth_date cannot be before 1900-01-01"),
        ({"birth_date": "not-a-date"}, "valid date"),
        ({"gender": "unknown"}, "Input should be"),
        ({"fitness_goal": "get_rich"}, "Input should be"),
        ({"email": "new@example.com"}, "Extra inputs are not permitted"),
        (
            {"avatar_url": "https://assets.example.test/avatar.png"},
            "Extra inputs are not permitted",
        ),
    ],
)
def test_patch_current_user_rejects_invalid_payloads(
    monkeypatch: Any,
    payload: dict[str, object],
    message: str,
) -> None:
    pool = ProfileUpdatePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch("/api/v1/accounts/me", json=payload)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert message in response.text
    assert pool.queries == []


def test_patch_current_user_rejects_future_birth_date(monkeypatch: Any) -> None:
    pool = ProfileUpdatePool()
    app = configure_test_app(monkeypatch, pool)
    future_date = datetime.now(UTC).date() + timedelta(days=2)

    try:
        with TestClient(app) as client:
            response = client.patch(
                "/api/v1/accounts/me",
                json={"birth_date": future_date.isoformat()},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert "birth_date cannot be in the future" in response.text
    assert pool.queries == []


def test_patch_current_user_requires_authentication(monkeypatch: Any) -> None:
    pool = ProfileUpdatePool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.patch("/api/v1/accounts/me", json={"first_name": "Janet"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert pool.queries == []
