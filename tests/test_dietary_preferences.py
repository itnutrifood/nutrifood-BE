from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.config.database import get_pool
from fastapi.testclient import TestClient

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
NOW = datetime(2026, 1, 1, tzinfo=UTC)

DEFAULT_PREFERENCES = {
    "diet_type": None,
    "daily_calorie_goal": None,
    "meals_per_day": None,
    "prefer_organic": False,
    "gluten_free_only": False,
    "meal_prep_friendly": False,
}

VALID_PREFERENCES = {
    "diet_type": "mediterranean",
    "daily_calorie_goal": 2200,
    "meals_per_day": 4,
    "prefer_organic": True,
    "gluten_free_only": False,
    "meal_prep_friendly": True,
}


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def current_user() -> UserIdentity:
    return UserIdentity(
        id=USER_ID,
        firebase_uid="firebase-user-uid",
        first_name="Jane",
        last_name="Doe",
        email="jane@example.com",
        registration_provider="password",
        sign_in_provider="password",
        roles=frozenset(),
        created_at=NOW,
        updated_at=NOW,
    )


class DietaryPreferencesPool:
    def __init__(self, record: dict[str, object] | None = None) -> None:
        self.record = record
        self.upserts: list[tuple[str, tuple[object, ...]]] = []

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "INSERT INTO user_dietary_preferences" in query:
            assert "ON CONFLICT (user_id) DO UPDATE" in query
            assert "RETURNING" in query
            self.upserts.append((query, args))
            assert args[0] == USER_ID
            self.record = {
                "diet_type": args[1],
                "daily_calorie_goal": args[2],
                "meals_per_day": args[3],
                "prefer_organic": args[4],
                "gluten_free_only": args[5],
                "meal_prep_friendly": args[6],
            }
            return self.record

        assert "FROM user_dietary_preferences" in query
        assert "WHERE user_id = $1" in query
        assert args == (USER_ID,)
        return self.record


def configure_test_app(monkeypatch: Any, pool: object, *, authenticated: bool = True) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_pool] = lambda: pool
    if authenticated:
        app.dependency_overrides[get_current_user] = current_user
    return app


def test_get_returns_defaults_when_no_preferences_are_stored(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, DietaryPreferencesPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/users/dietary-preferences")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == DEFAULT_PREFERENCES


def test_get_returns_stored_preferences(monkeypatch: Any) -> None:
    pool = DietaryPreferencesPool(record=dict(VALID_PREFERENCES))
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/users/dietary-preferences")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == VALID_PREFERENCES


def test_put_upserts_preferences_and_get_returns_them(monkeypatch: Any) -> None:
    pool = DietaryPreferencesPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            put_response = client.put("/api/v1/users/dietary-preferences", json=VALID_PREFERENCES)
            get_response = client.get("/api/v1/users/dietary-preferences")
    finally:
        app.dependency_overrides.clear()

    assert put_response.status_code == 200
    assert put_response.json() == VALID_PREFERENCES
    assert get_response.status_code == 200
    assert get_response.json() == VALID_PREFERENCES
    assert len(pool.upserts) == 1
    _, args = pool.upserts[0]
    assert args == (USER_ID, "mediterranean", 2200, 4, True, False, True)


def test_put_accepts_null_optional_values(monkeypatch: Any) -> None:
    pool = DietaryPreferencesPool(record=dict(VALID_PREFERENCES))
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put("/api/v1/users/dietary-preferences", json=DEFAULT_PREFERENCES)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == DEFAULT_PREFERENCES
    _, args = pool.upserts[0]
    assert args == (USER_ID, None, None, None, False, False, False)


@pytest.mark.parametrize("calorie_goal", [800, 3500])
def test_put_accepts_calorie_goal_bounds(monkeypatch: Any, calorie_goal: int) -> None:
    pool = DietaryPreferencesPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(
                "/api/v1/users/dietary-preferences",
                json={**VALID_PREFERENCES, "daily_calorie_goal": calorie_goal},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["daily_calorie_goal"] == calorie_goal


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"daily_calorie_goal": 799}, "greater than or equal to 800"),
        ({"daily_calorie_goal": 3501}, "less than or equal to 3500"),
        ({"meals_per_day": 1}, "greater than or equal to 2"),
        ({"meals_per_day": 7}, "less than or equal to 6"),
        ({"diet_type": "carnivore"}, "Input should be"),
        ({"prefer_organic": None}, "Input should be a valid boolean"),
        ({"unknown_field": True}, "Extra inputs are not permitted"),
    ],
)
def test_put_rejects_invalid_preferences(
    monkeypatch: Any,
    overrides: dict[str, object],
    message: str,
) -> None:
    pool = DietaryPreferencesPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(
                "/api/v1/users/dietary-preferences",
                json={**VALID_PREFERENCES, **overrides},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert message in response.text
    assert pool.upserts == []


def test_put_requires_full_preference_set(monkeypatch: Any) -> None:
    pool = DietaryPreferencesPool()
    app = configure_test_app(monkeypatch, pool)
    partial_payload = {
        key: value for key, value in VALID_PREFERENCES.items() if key != "meals_per_day"
    }

    try:
        with TestClient(app) as client:
            response = client.put("/api/v1/users/dietary-preferences", json=partial_payload)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert "meals_per_day" in response.text
    assert pool.upserts == []


@pytest.mark.parametrize("method", ["get", "put"])
def test_dietary_preferences_require_authentication(monkeypatch: Any, method: str) -> None:
    pool = DietaryPreferencesPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            if method == "get":
                response = client.get("/api/v1/users/dietary-preferences")
            else:
                response = client.put(
                    "/api/v1/users/dietary-preferences",
                    json=VALID_PREFERENCES,
                )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert pool.upserts == []
