import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import asyncpg
import pytest
from backend.apps.admin import auth as admin_auth_module
from backend.config.database import get_pool
from fastapi.testclient import TestClient

SUBSCRIPTION_PLAN_ID = UUID("30000000-0000-0000-0000-000000000001")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000001")
SECOND_PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000002")
THIRD_PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000003")
UNKNOWN_PRODUCT_ID = UUID("10000000-0000-0000-0000-0000000000ff")
NOW = datetime(2026, 1, 1, tzinfo=UTC)
SAMPLE_PRODUCT_NOT_FOUND = {"detail": "Subscription plan sample product not found"}


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


class AsyncContext:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, *args: object) -> None:
        return None


def localized_text(en_us: str) -> dict[str, str]:
    return {
        "HY-AM": f"{en_us} HY",
        "EN-US": en_us,
        "RU-RU": f"{en_us} RU",
    }


def localized_info(en_us: str) -> dict[str, list[str]]:
    return {
        "HY-AM": [f"{en_us} HY"],
        "EN-US": [en_us],
        "RU-RU": [f"{en_us} RU"],
    }


def subscription_payload() -> dict[str, object]:
    return {
        "slug": "protein-pack",
        "name": localized_text("Protein Pack"),
        "description": {"EN-US": "High-protein meals for fitness goals"},
        "price": "129.00",
        "billing_interval": localized_text("week"),
        "meal_count_label": {"EN-US": "7 meals"},
        "is_popular": True,
        "status": "active",
        "sort_order": 20,
        "additional_info": localized_info("45g+ protein per meal"),
    }


def plan_details_payload() -> dict[str, object]:
    return {
        "tagline": localized_text("Engineered for peak performance"),
        "highlights": localized_info("42g+ protein"),
        "perks": {
            "HY-AM": ["Free delivery HY", "Cancel anytime HY"],
            "EN-US": ["Free delivery", "Cancel or pause anytime"],
            "RU-RU": ["Free delivery RU", "Cancel anytime RU"],
        },
        "badge": "best_value",
        "image_url": "https://assets.example.test/subscription-plans/images/plan.webp",
    }


def daily_schedule_payload() -> list[dict[str, object]]:
    return [
        {
            "time": "08:00",
            "label": localized_text("Breakfast"),
            "meal_name": localized_text("Protein oats"),
            "calories_kcal": 420,
        },
        {"time": "11:00", "label": localized_text("Snack"), "meal_name": {"EN-US": "Greek yogurt"}},
        {"time": "13:30", "label": localized_text("Lunch"), "calories_kcal": 650},
    ]


# What the API returns for daily_schedule_payload(): every key, with unset values as null.
EXPECTED_ADMIN_DAILY_SCHEDULE = [
    {
        "time": "08:00",
        "label": localized_text("Breakfast"),
        "meal_name": localized_text("Protein oats"),
        "calories_kcal": 420,
    },
    {
        "time": "11:00",
        "label": localized_text("Snack"),
        "meal_name": {"EN-US": "Greek yogurt"},
        "calories_kcal": None,
    },
    {
        "time": "13:30",
        "label": localized_text("Lunch"),
        "meal_name": None,
        "calories_kcal": 650,
    },
]
# What is stored for daily_schedule_payload(): unset optional keys are omitted.
EXPECTED_STORED_DAILY_SCHEDULE = [
    {
        "time": "08:00",
        "label": localized_text("Breakfast"),
        "meal_name": localized_text("Protein oats"),
        "calories_kcal": 420,
    },
    {"time": "11:00", "label": localized_text("Snack"), "meal_name": {"EN-US": "Greek yogurt"}},
    {"time": "13:30", "label": localized_text("Lunch"), "calories_kcal": 650},
]


def schedule_entry(time: str, **overrides: object) -> dict[str, object]:
    return {"time": time, "label": localized_text("Meal"), **overrides}


def subscription_record(
    *,
    subscription_plan_id: UUID = SUBSCRIPTION_PLAN_ID,
    slug: str = "protein-pack",
    name: str | None = None,
    description: str | None = None,
    price: Decimal = Decimal("129.00"),
    billing_interval: str | None = None,
    meal_count_label: str | None = None,
    is_popular: bool = True,
    status: str = "active",
    sort_order: int = 20,
    additional_info: str | None = None,
    tagline: str = "{}",
    highlights: str = "{}",
    perks: str = "{}",
    badge: str | None = None,
    image_url: str | None = None,
    daily_schedule: str = "[]",
    sample_product_ids: list[UUID] | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "id": subscription_plan_id,
        "slug": slug,
        "name": name or json.dumps(localized_text("Protein Pack")),
        "description": description or json.dumps({"EN-US": "High-protein meals"}),
        "price": price,
        "billing_interval": billing_interval or json.dumps(localized_text("week")),
        "meal_count_label": meal_count_label or json.dumps({"EN-US": "7 meals"}),
        "is_popular": is_popular,
        "status": status,
        "sort_order": sort_order,
        "additional_info": additional_info or json.dumps(localized_info("45g+ protein per meal")),
        "tagline": tagline,
        "highlights": highlights,
        "perks": perks,
        "badge": badge,
        "image_url": image_url,
        "daily_schedule": daily_schedule,
        "created_at": NOW,
        "updated_at": NOW,
    }
    if sample_product_ids is not None:
        record["sample_product_ids"] = sample_product_ids
    return record


class TransactionalPool:
    def __init__(self, *, known_product_ids: set[UUID] | None = None) -> None:
        self.known_product_ids = known_product_ids or {
            PRODUCT_ID,
            SECOND_PRODUCT_ID,
            THIRD_PRODUCT_ID,
        }
        self.product_lookups: list[list[UUID]] = []
        self.executed: list[tuple[str, tuple[object, ...]]] = []
        self.fail_sample_insert = False

    def acquire(self) -> AsyncContext:
        return AsyncContext(self)

    def transaction(self) -> AsyncContext:
        return AsyncContext(self)

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "FROM products" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        product_ids = args[0]
        assert isinstance(product_ids, list)
        self.product_lookups.append(product_ids)
        return [
            {"id": product_id} for product_id in product_ids if product_id in self.known_product_ids
        ]

    async def execute(self, query: str, *args: object) -> str:
        if "DELETE FROM subscription_plan_products" in query:
            assert args == (SUBSCRIPTION_PLAN_ID,)
            self.executed.append(("delete", args))
            return "DELETE 2"
        if "INSERT INTO subscription_plan_products" in query:
            assert "WITH ORDINALITY" in query
            self.executed.append(("insert", args))
            if self.fail_sample_insert:
                raise asyncpg.ForeignKeyViolationError
            product_ids = args[1]
            assert isinstance(product_ids, list)
            return f"INSERT 0 {len(product_ids)}"
        raise AssertionError(f"Unexpected query: {query}")


class CreateSubscriptionPlanPool(TransactionalPool):
    def __init__(self, *, known_product_ids: set[UUID] | None = None) -> None:
        super().__init__(known_product_ids=known_product_ids)
        self.insert_args: tuple[object, ...] | None = None

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "INSERT INTO subscription_plans" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        self.insert_args = args
        return subscription_record(
            slug=str(args[0]),
            name=str(args[1]),
            description=str(args[2]),
            price=args[3] if isinstance(args[3], Decimal) else Decimal(str(args[3])),
            billing_interval=str(args[4]),
            meal_count_label=str(args[5]),
            is_popular=bool(args[6]),
            status=str(args[7]),
            sort_order=int(str(args[8])),
            additional_info=str(args[9]),
            tagline=str(args[10]),
            highlights=str(args[11]),
            perks=str(args[12]),
            badge=args[13] if isinstance(args[13], str) else None,
            image_url=args[14] if isinstance(args[14], str) else None,
            daily_schedule=str(args[15]),
        )


class ListSubscriptionPlanPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "SELECT count(*) AS total" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        assert args == ("active", True)
        return {"total": 101}

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "FROM subscription_plans" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        assert "FROM subscription_plan_products AS spp" in query
        assert "AS sample_product_ids" in query
        assert args == ("active", True, 50, 50)
        return [
            subscription_record(
                badge="new",
                tagline=json.dumps({"EN-US": "Engineered for peak performance"}),
                sample_product_ids=[SECOND_PRODUCT_ID, PRODUCT_ID],
            )
        ]


class ReadSubscriptionPlanPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "FROM subscription_plans" in query
        assert "AS sample_product_ids" in query
        assert "daily_schedule" in query
        assert args == (SUBSCRIPTION_PLAN_ID,)
        return subscription_record(
            image_url="https://assets.example.test/subscription-plans/images/plan.png",
            daily_schedule=json.dumps(EXPECTED_STORED_DAILY_SCHEDULE),
            sample_product_ids=[PRODUCT_ID, THIRD_PRODUCT_ID],
        )


class UpdateSubscriptionPlanPool(TransactionalPool):
    def __init__(
        self,
        *,
        stored_sample_product_ids: list[UUID] | None = None,
        known_product_ids: set[UUID] | None = None,
    ) -> None:
        super().__init__(known_product_ids=known_product_ids)
        self.update_query: str | None = None
        self.update_args: tuple[object, ...] | None = None
        self.stored_sample_product_ids = stored_sample_product_ids or [PRODUCT_ID]
        self.stored_daily_schedule = json.dumps(EXPECTED_STORED_DAILY_SCHEDULE)

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "UPDATE subscription_plans" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        assert "AS sample_product_ids" in query
        self.update_query = query
        self.update_args = args
        price = args[0] if isinstance(args[0], Decimal) else Decimal("129.00")
        if "daily_schedule = $1::jsonb" in query:
            self.stored_daily_schedule = str(args[0])
        return subscription_record(
            price=price,
            daily_schedule=self.stored_daily_schedule,
            sample_product_ids=self.stored_sample_product_ids,
        )


class DeleteSubscriptionPlanPool:
    def __init__(self, *, has_subscriptions: bool = False) -> None:
        self.deleted_subscription_plan_id: UUID | None = None
        self.has_subscriptions = has_subscriptions

    async def execute(self, query: str, *args: object) -> str:
        if "DELETE FROM subscription_plans" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        self.deleted_subscription_plan_id = args[0] if isinstance(args[0], UUID) else None
        if self.has_subscriptions:
            raise asyncpg.ForeignKeyViolationError
        return "DELETE 1"


class UnexpectedQueryPool:
    def acquire(self) -> AsyncContext:
        raise AssertionError("Unexpected database access")

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        raise AssertionError(f"Unexpected query: {query}")

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        raise AssertionError(f"Unexpected query: {query}")


def configure_test_app(monkeypatch: Any, pool: object) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[admin_auth_module.admin_auth] = lambda: admin_auth_module.AdminUser(
        id=ADMIN_ID,
        username="admin@mail.com",
        token_version=1,
    )
    app.dependency_overrides[get_pool] = lambda: pool
    return app


def test_admin_can_create_subscription_plan(monkeypatch: Any) -> None:
    pool = CreateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/admin/subscriptions", json=subscription_payload())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["slug"] == "protein-pack"
    assert response.json()["is_popular"] is True
    assert response.json()["additional_info"] == localized_info("45g+ protein per meal")
    assert response.json()["tagline"] == {}
    assert response.json()["highlights"] == {}
    assert response.json()["perks"] == {}
    assert response.json()["badge"] is None
    assert response.json()["image_url"] is None
    assert response.json()["sample_product_ids"] == []
    assert response.json()["daily_schedule"] == []
    assert pool.insert_args is not None
    assert json.loads(str(pool.insert_args[1])) == localized_text("Protein Pack")
    assert json.loads(str(pool.insert_args[9])) == localized_info("45g+ protein per meal")
    assert pool.insert_args[10:] == ("{}", "{}", "{}", None, None, "[]")
    assert pool.product_lookups == []
    assert pool.executed == []


def test_admin_can_create_subscription_plan_with_details(monkeypatch: Any) -> None:
    pool = CreateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)
    details = plan_details_payload()

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={
                    **subscription_payload(),
                    **details,
                    "sample_product_ids": [str(SECOND_PRODUCT_ID), str(PRODUCT_ID)],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    payload = response.json()
    assert payload["tagline"] == details["tagline"]
    assert payload["highlights"] == details["highlights"]
    assert payload["perks"] == details["perks"]
    assert payload["badge"] == "best_value"
    assert payload["image_url"] == details["image_url"]
    assert payload["sample_product_ids"] == [str(SECOND_PRODUCT_ID), str(PRODUCT_ID)]

    assert pool.insert_args is not None
    assert json.loads(str(pool.insert_args[10])) == details["tagline"]
    assert json.loads(str(pool.insert_args[11])) == details["highlights"]
    assert json.loads(str(pool.insert_args[12])) == details["perks"]
    assert pool.insert_args[13] == "best_value"
    assert pool.insert_args[14] == details["image_url"]
    assert pool.product_lookups == [[SECOND_PRODUCT_ID, PRODUCT_ID]]
    assert pool.executed == [
        ("delete", (SUBSCRIPTION_PLAN_ID,)),
        ("insert", (SUBSCRIPTION_PLAN_ID, [SECOND_PRODUCT_ID, PRODUCT_ID])),
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"badge": "popular"},
        {"badge": ""},
        {"image_url": "   "},
        {"image_url": "https://assets.example.test/" + "a" * 2048},
        {"tagline": {"EN-US": "   "}},
        {"tagline": {"ES-ES": "Hola"}},
        {"highlights": {"EN-US": []}},
        {"perks": {"EN-US": ["   "]}},
        {"perks": {"EN-US": "Free delivery"}},
        {"sample_product_ids": [str(PRODUCT_ID), str(PRODUCT_ID)]},
        {"sample_product_ids": [str(UUID(int=index + 1)) for index in range(21)]},
        {"sample_product_ids": ["not-a-uuid"]},
    ],
)
def test_admin_create_subscription_plan_validates_details(
    monkeypatch: Any,
    overrides: dict[str, object],
) -> None:
    app = configure_test_app(monkeypatch, UnexpectedQueryPool())

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={**subscription_payload(), **overrides},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_admin_can_create_subscription_plan_with_daily_schedule(monkeypatch: Any) -> None:
    pool = CreateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={**subscription_payload(), "daily_schedule": daily_schedule_payload()},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["daily_schedule"] == EXPECTED_ADMIN_DAILY_SCHEDULE
    assert pool.insert_args is not None
    assert json.loads(str(pool.insert_args[15])) == EXPECTED_STORED_DAILY_SCHEDULE


def test_admin_create_subscription_plan_accepts_ten_schedule_entries(monkeypatch: Any) -> None:
    schedule = [schedule_entry(f"{hour:02d}:00", calories_kcal=5000) for hour in range(10)]
    schedule[0]["calories_kcal"] = 0
    pool = CreateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={**subscription_payload(), "daily_schedule": schedule},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert [entry["time"] for entry in response.json()["daily_schedule"]] == [
        f"{hour:02d}:00" for hour in range(10)
    ]
    assert pool.insert_args is not None
    assert json.loads(str(pool.insert_args[15])) == schedule


def test_admin_create_subscription_plan_drops_empty_meal_name(monkeypatch: Any) -> None:
    pool = CreateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={
                    **subscription_payload(),
                    "daily_schedule": [
                        schedule_entry(" 07:45 ", meal_name={}, calories_kcal=None),
                    ],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["daily_schedule"] == [
        {"time": "07:45", "label": localized_text("Meal"), "meal_name": None, "calories_kcal": None}
    ]
    assert pool.insert_args is not None
    assert json.loads(str(pool.insert_args[15])) == [
        {"time": "07:45", "label": localized_text("Meal")}
    ]


@pytest.mark.parametrize(
    "daily_schedule",
    [
        pytest.param(None, id="null"),
        pytest.param({"time": "08:00"}, id="not-a-list"),
        pytest.param([schedule_entry("8:00")], id="time-without-zero-padding"),
        pytest.param([schedule_entry("24:00")], id="time-hour-out-of-range"),
        pytest.param([schedule_entry("08:60")], id="time-minute-out-of-range"),
        pytest.param([schedule_entry("08:00:00")], id="time-with-seconds"),
        pytest.param([schedule_entry("8am")], id="time-12-hour"),
        pytest.param([schedule_entry("")], id="time-blank"),
        pytest.param([{"label": localized_text("Meal")}], id="time-missing"),
        pytest.param([{"time": 800, "label": localized_text("Meal")}], id="time-not-string"),
        pytest.param(
            [schedule_entry("08:00"), schedule_entry("08:00")],
            id="duplicate-times",
        ),
        pytest.param(
            [schedule_entry("12:00"), schedule_entry("08:00")],
            id="unordered-times",
        ),
        pytest.param(
            [schedule_entry(f"{hour:02d}:00") for hour in range(11)],
            id="more-than-ten-entries",
        ),
        pytest.param([schedule_entry("08:00", calories_kcal=-1)], id="calories-negative"),
        pytest.param([schedule_entry("08:00", calories_kcal=5001)], id="calories-too-high"),
        pytest.param([schedule_entry("08:00", calories_kcal=420.5)], id="calories-fractional"),
        pytest.param([schedule_entry("08:00", calories_kcal="420")], id="calories-string"),
        pytest.param([schedule_entry("08:00", calories_kcal=True)], id="calories-boolean"),
        pytest.param([{"time": "08:00"}], id="label-missing"),
        pytest.param(
            [{"time": "08:00", "label": {"EN-US": "Breakfast"}}],
            id="label-missing-languages",
        ),
        pytest.param(
            [{"time": "08:00", "label": {**localized_text("Breakfast"), "RU-RU": "   "}}],
            id="label-blank-language",
        ),
        pytest.param(
            [{"time": "08:00", "label": {**localized_text("Breakfast"), "ES-ES": "Desayuno"}}],
            id="label-unsupported-language",
        ),
        pytest.param([{"time": "08:00", "label": "Breakfast"}], id="label-not-localized"),
        pytest.param(
            [schedule_entry("08:00", meal_name={"EN-US": "   "})],
            id="meal-name-blank",
        ),
        pytest.param(
            [schedule_entry("08:00", meal_name={"EN-US": "a" * 256})],
            id="meal-name-too-long",
        ),
        pytest.param(
            [schedule_entry("08:00", meal_name={"ES-ES": "Avena"})],
            id="meal-name-unsupported-language",
        ),
        pytest.param([schedule_entry("08:00", meal_name="Oats")], id="meal-name-not-localized"),
        pytest.param([schedule_entry("08:00", notes="extra")], id="unknown-entry-field"),
    ],
)
def test_admin_create_subscription_plan_validates_daily_schedule(
    monkeypatch: Any,
    daily_schedule: object,
) -> None:
    app = configure_test_app(monkeypatch, UnexpectedQueryPool())

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={**subscription_payload(), "daily_schedule": daily_schedule},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_admin_create_subscription_plan_explains_daily_schedule_order_errors(
    monkeypatch: Any,
) -> None:
    app = configure_test_app(monkeypatch, UnexpectedQueryPool())

    try:
        with TestClient(app) as client:
            duplicate_response = client.post(
                "/api/v1/admin/subscriptions",
                json={
                    **subscription_payload(),
                    "daily_schedule": [schedule_entry("08:00"), schedule_entry("08:00")],
                },
            )
            unordered_response = client.post(
                "/api/v1/admin/subscriptions",
                json={
                    **subscription_payload(),
                    "daily_schedule": [schedule_entry("12:00"), schedule_entry("08:00")],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert duplicate_response.status_code == 422
    assert "daily_schedule times must be unique" in duplicate_response.text
    assert unordered_response.status_code == 422
    assert "daily_schedule entries must be ordered by ascending time" in unordered_response.text


def test_admin_create_subscription_plan_accepts_twenty_sample_products(monkeypatch: Any) -> None:
    product_ids = [UUID(int=index + 1) for index in range(20)]
    pool = CreateSubscriptionPlanPool(known_product_ids=set(product_ids))
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={
                    **subscription_payload(),
                    "sample_product_ids": [str(product_id) for product_id in product_ids],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["sample_product_ids"] == [str(product_id) for product_id in product_ids]


def test_admin_create_subscription_plan_rejects_unknown_sample_product(monkeypatch: Any) -> None:
    pool = CreateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={
                    **subscription_payload(),
                    "sample_product_ids": [str(PRODUCT_ID), str(UNKNOWN_PRODUCT_ID)],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == SAMPLE_PRODUCT_NOT_FOUND
    assert pool.insert_args is None
    assert pool.executed == []


def test_admin_create_subscription_plan_maps_sample_product_race(monkeypatch: Any) -> None:
    pool = CreateSubscriptionPlanPool()
    pool.fail_sample_insert = True
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/subscriptions",
                json={**subscription_payload(), "sample_product_ids": [str(PRODUCT_ID)]},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == SAMPLE_PRODUCT_NOT_FOUND


def test_admin_can_list_subscription_plans(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, ListSubscriptionPlanPool())

    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/admin/subscriptions?status=active&is_popular=true&page=2&limit=50"
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["total"] == 101
    assert response.json()["page"] == 2
    assert response.json()["limit"] == 50
    assert response.json()["total_pages"] == 3
    assert "offset" not in response.json()
    item = response.json()["items"][0]
    assert item["slug"] == "protein-pack"
    assert item["badge"] == "new"
    assert item["tagline"] == {"EN-US": "Engineered for peak performance"}
    assert item["sample_product_ids"] == [str(SECOND_PRODUCT_ID), str(PRODUCT_ID)]
    assert item["daily_schedule"] == []


def test_admin_can_read_subscription_plan(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, ReadSubscriptionPlanPool())

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["image_url"] == (
        "https://assets.example.test/subscription-plans/images/plan.png"
    )
    assert response.json()["sample_product_ids"] == [str(PRODUCT_ID), str(THIRD_PRODUCT_ID)]
    assert response.json()["daily_schedule"] == EXPECTED_ADMIN_DAILY_SCHEDULE


def test_admin_can_update_subscription_plan(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={"price": "119.00"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.update_args == (Decimal("119.00"), SUBSCRIPTION_PLAN_ID)
    assert pool.update_query is not None
    assert "daily_schedule =" not in pool.update_query
    assert response.json()["sample_product_ids"] == [str(PRODUCT_ID)]
    assert response.json()["daily_schedule"] == EXPECTED_ADMIN_DAILY_SCHEDULE
    assert pool.product_lookups == []
    assert pool.executed == []


def test_admin_can_update_subscription_plan_details(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)
    details = plan_details_payload()

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json=details,
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.update_query is not None
    for assignment in (
        "tagline = $1::jsonb",
        "highlights = $2::jsonb",
        "perks = $3::jsonb",
        "badge = $4",
        "image_url = $5",
    ):
        assert assignment in pool.update_query
    assert pool.update_args is not None
    assert json.loads(str(pool.update_args[0])) == details["tagline"]
    assert json.loads(str(pool.update_args[1])) == details["highlights"]
    assert json.loads(str(pool.update_args[2])) == details["perks"]
    assert pool.update_args[3:] == ("best_value", details["image_url"], SUBSCRIPTION_PLAN_ID)


def test_admin_can_clear_subscription_plan_badge_and_image(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={"badge": None, "image_url": None},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.update_query is not None
    assert "badge = $1" in pool.update_query
    assert "image_url = $2" in pool.update_query
    assert pool.update_args == (None, None, SUBSCRIPTION_PLAN_ID)


@pytest.mark.parametrize(
    "payload",
    [
        {"tagline": None},
        {"highlights": None},
        {"perks": None},
        {"sample_product_ids": None},
        {"badge": "featured"},
        {"sample_product_ids": [str(PRODUCT_ID), str(PRODUCT_ID)]},
        {"daily_schedule": None},
        {"daily_schedule": [schedule_entry("12:00"), schedule_entry("08:00")]},
        {"daily_schedule": [schedule_entry("08:00"), schedule_entry("08:00")]},
        {"daily_schedule": [schedule_entry("08:00", calories_kcal=6000)]},
        {"daily_schedule": [{"time": "08:00", "label": {"EN-US": "Breakfast"}}]},
    ],
)
def test_admin_update_subscription_plan_validates_details(
    monkeypatch: Any,
    payload: dict[str, object],
) -> None:
    app = configure_test_app(monkeypatch, UnexpectedQueryPool())

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json=payload,
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_admin_update_replaces_daily_schedule(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)
    new_schedule = [
        schedule_entry("09:00", meal_name={"EN-US": "Egg muffins"}, calories_kcal=380),
        schedule_entry("19:00"),
    ]

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={"daily_schedule": new_schedule},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.update_query is not None
    assert "daily_schedule = $1::jsonb" in pool.update_query
    assert pool.update_args is not None
    assert json.loads(str(pool.update_args[0])) == new_schedule
    assert pool.update_args[1:] == (SUBSCRIPTION_PLAN_ID,)
    assert response.json()["daily_schedule"] == [
        {
            "time": "09:00",
            "label": localized_text("Meal"),
            "meal_name": {"EN-US": "Egg muffins"},
            "calories_kcal": 380,
        },
        {
            "time": "19:00",
            "label": localized_text("Meal"),
            "meal_name": None,
            "calories_kcal": None,
        },
    ]
    assert pool.executed == []


def test_admin_update_with_empty_daily_schedule_clears_it(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={"daily_schedule": []},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.update_query is not None
    assert "daily_schedule = $1::jsonb" in pool.update_query
    assert pool.update_args == ("[]", SUBSCRIPTION_PLAN_ID)
    assert response.json()["daily_schedule"] == []


def test_admin_update_replaces_sample_products(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool(stored_sample_product_ids=[PRODUCT_ID])
    app = configure_test_app(monkeypatch, pool)
    new_sample_product_ids = [THIRD_PRODUCT_ID, SECOND_PRODUCT_ID]

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={
                    "sample_product_ids": [str(product_id) for product_id in new_sample_product_ids]
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["sample_product_ids"] == [
        str(product_id) for product_id in new_sample_product_ids
    ]
    assert pool.update_query is not None
    assert "SET updated_at = now()" in pool.update_query
    assert pool.update_args == (SUBSCRIPTION_PLAN_ID,)
    assert pool.product_lookups == [new_sample_product_ids]
    assert pool.executed == [
        ("delete", (SUBSCRIPTION_PLAN_ID,)),
        ("insert", (SUBSCRIPTION_PLAN_ID, new_sample_product_ids)),
    ]


def test_admin_update_with_empty_sample_products_clears_them(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool(stored_sample_product_ids=[PRODUCT_ID])
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={"price": "99.00", "sample_product_ids": []},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["sample_product_ids"] == []
    assert pool.update_args == (Decimal("99.00"), SUBSCRIPTION_PLAN_ID)
    assert pool.executed == [("delete", (SUBSCRIPTION_PLAN_ID,))]


def test_admin_update_rejects_unknown_sample_product(monkeypatch: Any) -> None:
    pool = UpdateSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}",
                json={"sample_product_ids": [str(UNKNOWN_PRODUCT_ID)]},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == SAMPLE_PRODUCT_NOT_FOUND
    assert pool.update_args is None
    assert pool.executed == []


def test_admin_delete_subscription_plan_returns_no_content(monkeypatch: Any) -> None:
    pool = DeleteSubscriptionPlanPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.delete(f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 204
    assert response.content == b""
    assert pool.deleted_subscription_plan_id == SUBSCRIPTION_PLAN_ID


def test_admin_cannot_delete_plan_with_subscription_history(monkeypatch: Any) -> None:
    pool = DeleteSubscriptionPlanPool(has_subscriptions=True)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.delete(f"/api/v1/admin/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Subscription plan has subscription history and cannot be deleted"
    }
