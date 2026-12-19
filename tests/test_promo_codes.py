import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import asyncpg
import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.apps.admin import auth as admin_auth_module
from backend.apps.promotions import repository as promotions_repository
from backend.apps.promotions.enums import PromoDiscountType
from backend.apps.promotions.exceptions import (
    InactivePromoCodeError,
    PromoCodeExpiredError,
    PromoCodeLimitReachedError,
    PromoCodeMinSubtotalNotMetError,
    PromoCodeNotStartedError,
    PromoCodeRejectedError,
    PromoCodeUserLimitReachedError,
    UnknownPromoCodeError,
)
from backend.apps.promotions.rules import (
    PromoCodeTerms,
    calculate_discount,
    ensure_promo_code_usable,
    promo_code_settings_problem,
    quote_promo_code,
)
from backend.config.database import get_pool
from fastapi.testclient import TestClient

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
PROMO_CODE_ID = UUID("80000000-0000-0000-0000-000000000001")
OTHER_PROMO_CODE_ID = UUID("80000000-0000-0000-0000-000000000002")
NOW = datetime(2026, 1, 1, tzinfo=UTC)
PERCENT = PromoDiscountType.PERCENT
FIXED = PromoDiscountType.FIXED


# Discount maths


@pytest.mark.parametrize(
    ("subtotal", "discount_type", "value", "cap", "expected"),
    [
        (Decimal("50.00"), PERCENT, Decimal("10"), None, Decimal("5.00")),
        # 10.05 * 10% = 1.005, rounded half up to the cent.
        (Decimal("10.05"), PERCENT, Decimal("10"), None, Decimal("1.01")),
        (Decimal("25.98"), PERCENT, Decimal("10"), None, Decimal("2.60")),
        (Decimal("33.33"), PERCENT, Decimal("12.5"), None, Decimal("4.17")),
        (Decimal("200.00"), PERCENT, Decimal("20"), Decimal("15.00"), Decimal("15.00")),
        (Decimal("50.00"), PERCENT, Decimal("20"), Decimal("15.00"), Decimal("10.00")),
        (Decimal("42.50"), PERCENT, Decimal("100"), None, Decimal("42.50")),
        (Decimal("50.00"), FIXED, Decimal("7.50"), None, Decimal("7.50")),
        # A fixed discount never exceeds the subtotal, so the total never goes negative.
        (Decimal("4.99"), FIXED, Decimal("10.00"), None, Decimal("4.99")),
        (Decimal("0.00"), FIXED, Decimal("10.00"), None, Decimal("0.00")),
        (Decimal("0.00"), PERCENT, Decimal("50"), None, Decimal("0.00")),
    ],
)
def test_calculate_discount(
    subtotal: Decimal,
    discount_type: PromoDiscountType,
    value: Decimal,
    cap: Decimal | None,
    expected: Decimal,
) -> None:
    discount = calculate_discount(subtotal, discount_type, value, cap)

    assert discount == expected
    assert discount.as_tuple().exponent == -2


# Usability rules


def terms(**changes: Any) -> PromoCodeTerms:
    values: dict[str, Any] = {
        "id": PROMO_CODE_ID,
        "code": "SAVE10",
        "discount_type": PERCENT,
        "discount_value": Decimal("10.00"),
        "max_discount_amount": None,
        "min_subtotal": None,
        "starts_at": None,
        "ends_at": None,
        "max_redemptions": None,
        "max_redemptions_per_user": None,
        "is_active": True,
    }
    values.update(changes)
    return PromoCodeTerms(**values)


@pytest.mark.parametrize(
    ("changes", "subtotal", "redemption_count", "user_redemption_count", "error"),
    [
        ({"is_active": False}, "30.00", 0, 0, InactivePromoCodeError),
        ({"starts_at": NOW + timedelta(seconds=1)}, "30.00", 0, 0, PromoCodeNotStartedError),
        ({"ends_at": NOW}, "30.00", 0, 0, PromoCodeExpiredError),
        ({"ends_at": NOW - timedelta(days=1)}, "30.00", 0, 0, PromoCodeExpiredError),
        ({"min_subtotal": Decimal("30.01")}, "30.00", 0, 0, PromoCodeMinSubtotalNotMetError),
        ({"max_redemptions": 3}, "30.00", 3, 0, PromoCodeLimitReachedError),
        ({"max_redemptions_per_user": 1}, "30.00", 1, 1, PromoCodeUserLimitReachedError),
    ],
)
def test_unusable_promo_code_raises_its_own_error(
    changes: dict[str, Any],
    subtotal: str,
    redemption_count: int,
    user_redemption_count: int,
    error: type[PromoCodeRejectedError],
) -> None:
    with pytest.raises(error):
        ensure_promo_code_usable(
            terms(**changes),
            subtotal=Decimal(subtotal),
            now=NOW,
            redemption_count=redemption_count,
            user_redemption_count=user_redemption_count,
        )


def test_promo_code_usable_on_its_boundaries() -> None:
    quote = quote_promo_code(
        terms(
            starts_at=NOW,
            ends_at=NOW + timedelta(seconds=1),
            min_subtotal=Decimal("30.00"),
            max_redemptions=3,
            max_redemptions_per_user=2,
            max_discount_amount=Decimal("2.00"),
        ),
        subtotal=Decimal("30.00"),
        now=NOW,
        redemption_count=2,
        user_redemption_count=1,
    )

    assert quote.promo_code_id == PROMO_CODE_ID
    assert quote.code == "SAVE10"
    assert quote.discount_amount == Decimal("2.00")


def test_rejection_details_are_stable_for_clients() -> None:
    assert UnknownPromoCodeError().detail() == {
        "code": "promo_code_not_found",
        "message": "Promo code not found",
    }
    assert PromoCodeMinSubtotalNotMetError(Decimal("20.00")).detail()["min_subtotal"] == "20.00"


@pytest.mark.parametrize(
    ("discount_type", "value", "cap", "starts_at", "ends_at", "problem"),
    [
        (PERCENT, Decimal("100"), Decimal("5"), None, None, None),
        (FIXED, Decimal("500"), None, NOW, NOW + timedelta(days=1), None),
        (PERCENT, Decimal("100.01"), None, None, None, "more than 100"),
        (FIXED, Decimal("5"), Decimal("3"), None, None, "only applies to percent"),
        (FIXED, Decimal("5"), None, NOW, NOW, "ends_at must be after starts_at"),
    ],
)
def test_promo_code_settings_problem(
    discount_type: PromoDiscountType,
    value: Decimal,
    cap: Decimal | None,
    starts_at: datetime | None,
    ends_at: datetime | None,
    problem: str | None,
) -> None:
    result = promo_code_settings_problem(
        discount_type=discount_type,
        discount_value=value,
        max_discount_amount=cap,
        starts_at=starts_at,
        ends_at=ends_at,
    )

    if problem is None:
        assert result is None
    else:
        assert result is not None and problem in result


# Cart preview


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


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def configure_test_app(
    monkeypatch: Any,
    pool: object,
    *,
    authenticated: bool = True,
    admin_authenticated: bool = False,
) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_pool] = lambda: pool
    if authenticated:
        app.dependency_overrides[get_current_user] = current_user
    if admin_authenticated:
        app.dependency_overrides[admin_auth_module.admin_auth] = lambda: (
            admin_auth_module.AdminUser(id=ADMIN_ID, username="admin@mail.com", token_version=1)
        )
    return app


def terms_record(**changes: object) -> dict[str, object]:
    record: dict[str, object] = {
        "id": PROMO_CODE_ID,
        "code": "SAVE10",
        "discount_type": "percent",
        "discount_value": Decimal("10.00"),
        "max_discount_amount": None,
        "min_subtotal": None,
        "starts_at": None,
        "ends_at": None,
        "max_redemptions": None,
        "max_redemptions_per_user": None,
        "is_active": True,
    }
    record.update(changes)
    return record


class PreviewPool:
    def __init__(
        self,
        *,
        cart: list[tuple[str, int]] | None = None,
        promo_code: dict[str, object] | None = None,
        redemption_count: int = 0,
        user_redemption_count: int = 0,
    ) -> None:
        self.cart = [("12.99", 2), ("5.50", 1)] if cart is None else cart
        self.promo_code = promo_code
        self.redemption_count = redemption_count
        self.user_redemption_count = user_redemption_count
        self.lookup_queries: list[str] = []
        self.lookup_args: list[tuple[object, ...]] = []

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "FROM user_cart_items AS ci" in query
        assert "FOR UPDATE" not in query
        assert args == (USER_ID,)
        return [{"price": Decimal(price), "quantity": quantity} for price, quantity in self.cart]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "FROM promo_codes AS pc" in query:
            self.lookup_queries.append(query)
            self.lookup_args.append(args)
            if self.promo_code is None or self.promo_code["code"] != args[0]:
                return None
            return self.promo_code
        assert "FROM promo_code_redemptions AS r" in query
        assert args == (PROMO_CODE_ID, USER_ID)
        return {
            "redemption_count": self.redemption_count,
            "user_redemption_count": self.user_redemption_count,
        }


def preview(monkeypatch: Any, pool: PreviewPool, code: object, **options: Any) -> Any:
    app = configure_test_app(monkeypatch, pool, **options)
    try:
        with TestClient(app) as client:
            return client.post("/api/v1/checkout/promo-code", json={"code": code})
    finally:
        app.dependency_overrides.clear()


def test_preview_applies_code_to_current_cart(monkeypatch: Any) -> None:
    pool = PreviewPool(promo_code=terms_record(max_discount_amount=Decimal("3.00")))

    response = preview(monkeypatch, pool, " save10 ")

    assert response.status_code == 200
    # Cart subtotal 2 x 12.99 + 5.50 = 31.48; 10% is 3.148, capped at 3.00.
    assert response.json() == {
        "code": "SAVE10",
        "discount_type": "percent",
        "discount_value": "10.00",
        "discount_amount": "3.00",
        "subtotal": "31.48",
        "delivery_fee": "0.00",
        "total": "28.48",
        "currency": "USD",
    }
    assert pool.lookup_args == [("SAVE10",)]
    # The preview neither locks the code nor redeems it.
    assert "FOR UPDATE" not in pool.lookup_queries[0]


def test_preview_fixed_discount_is_capped_at_subtotal(monkeypatch: Any) -> None:
    pool = PreviewPool(
        cart=[("4.00", 1)],
        promo_code=terms_record(discount_type="fixed", discount_value=Decimal("10.00")),
    )

    response = preview(monkeypatch, pool, "SAVE10")

    assert response.status_code == 200
    assert response.json()["discount_amount"] == "4.00"
    assert response.json()["total"] == "0.00"


@pytest.mark.parametrize(
    ("pool_options", "code", "status_code", "detail"),
    [
        (
            {"promo_code": terms_record()},
            "NOPE10",
            404,
            {"code": "promo_code_not_found", "message": "Promo code not found"},
        ),
        (
            {"promo_code": terms_record()},
            "bad code!",
            404,
            {"code": "promo_code_not_found", "message": "Promo code not found"},
        ),
        (
            {"promo_code": terms_record(is_active=False)},
            "SAVE10",
            422,
            {"code": "promo_code_inactive", "message": "This promo code is no longer active"},
        ),
        (
            {"promo_code": terms_record(ends_at=datetime(2020, 1, 1, tzinfo=UTC))},
            "SAVE10",
            422,
            {"code": "promo_code_expired", "message": "This promo code has expired"},
        ),
        (
            {"promo_code": terms_record(starts_at=datetime(2999, 1, 1, tzinfo=UTC))},
            "SAVE10",
            422,
            {"code": "promo_code_not_started", "message": "This promo code is not active yet"},
        ),
        (
            {"promo_code": terms_record(min_subtotal=Decimal("50.00"))},
            "SAVE10",
            422,
            {
                "code": "promo_code_min_subtotal_not_met",
                "message": "The cart subtotal is below the minimum for this promo code",
                "min_subtotal": "50.00",
            },
        ),
        (
            {"promo_code": terms_record(max_redemptions=10), "redemption_count": 10},
            "SAVE10",
            422,
            {
                "code": "promo_code_limit_reached",
                "message": "This promo code has reached its usage limit",
            },
        ),
        (
            {"promo_code": terms_record(max_redemptions_per_user=1), "user_redemption_count": 1},
            "SAVE10",
            422,
            {
                "code": "promo_code_user_limit_reached",
                "message": "You have already used this promo code the maximum number of times",
            },
        ),
        (
            {"promo_code": terms_record(), "cart": []},
            "SAVE10",
            409,
            {
                "code": "cart_empty",
                "message": "Add items to your cart before applying a promo code",
            },
        ),
    ],
)
def test_preview_reports_why_a_code_cannot_be_applied(
    monkeypatch: Any,
    pool_options: dict[str, Any],
    code: str,
    status_code: int,
    detail: dict[str, str],
) -> None:
    response = preview(monkeypatch, PreviewPool(**pool_options), code)

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}


def test_preview_validates_input_and_requires_authentication(monkeypatch: Any) -> None:
    pool = PreviewPool(promo_code=terms_record())

    assert preview(monkeypatch, pool, "   ").status_code == 422
    assert preview(monkeypatch, pool, "A" * 65).status_code == 422
    assert preview(monkeypatch, pool, "SAVE10", authenticated=False).status_code == 401


@pytest.mark.asyncio
async def test_quote_skips_lookup_for_codes_that_cannot_exist() -> None:
    pool = PreviewPool(promo_code=terms_record())

    with pytest.raises(UnknownPromoCodeError):
        await promotions_repository.quote_promo_code_for_user(
            pool,  # type: ignore[arg-type]
            code="no spaces allowed",
            user_id=USER_ID,
            subtotal=Decimal("10.00"),
            lock=True,
        )

    assert pool.lookup_queries == []


# Admin CRUD


def promo_code_record(**changes: object) -> dict[str, object]:
    record: dict[str, object] = {
        **terms_record(),
        "description": "Winter campaign",
        "redemption_count": 0,
        "created_at": NOW,
        "updated_at": NOW,
    }
    record.update(changes)
    return record


class AdminPromoPool:
    def __init__(self, *records: dict[str, object], redeemed: bool = False) -> None:
        self.records = {cast_uuid(record["id"]): record for record in records}
        self.redeemed = redeemed
        self.insert_args: tuple[object, ...] | None = None
        self.update_query: str | None = None
        self.update_args: tuple[object, ...] | None = None
        self.count_query: str | None = None
        self.count_args: tuple[object, ...] | None = None
        self.list_query: str | None = None
        self.list_args: tuple[object, ...] | None = None
        self.deleted_ids: list[object] = []

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "INSERT INTO promo_codes" in query:
            self.insert_args = args
            if any(record["code"] == args[0] for record in self.records.values()):
                raise asyncpg.UniqueViolationError
            assert "0 AS redemption_count" in query
            return promo_code_record(
                id=OTHER_PROMO_CODE_ID,
                code=args[0],
                discount_type=args[1],
                discount_value=args[2],
                max_discount_amount=args[3],
                min_subtotal=args[4],
                starts_at=args[5],
                ends_at=args[6],
                max_redemptions=args[7],
                max_redemptions_per_user=args[8],
                is_active=args[9],
                description=args[10],
            )
        if "count(*) AS total" in query:
            self.count_query = query
            self.count_args = args
            return {"total": len(self.records)}
        if "UPDATE promo_codes AS pc" in query:
            self.update_query = query
            self.update_args = args
            assert "AS redemption_count" in query
            record = self.records.get(cast_uuid(args[-1]))
            if record is None:
                return None
            set_clause = query.split("SET", 1)[1].split("WHERE", 1)[0]
            changes = {
                column: args[int(position) - 1]
                for column, position in re.findall(r"(\w+) = \$(\d+)", set_clause)
            }
            if "code" in changes and any(
                other["code"] == changes["code"] and other is not record
                for other in self.records.values()
            ):
                raise asyncpg.UniqueViolationError
            record.update(changes)
            return record
        assert "FROM promo_codes AS pc" in query
        assert "WHERE pc.id = $1" in query
        assert "AS redemption_count" in query
        return self.records.get(cast_uuid(args[0]))

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "FROM promo_codes AS pc" in query
        assert "ORDER BY pc.created_at DESC, pc.id DESC" in query
        self.list_query = query
        self.list_args = args
        return list(self.records.values())

    async def execute(self, query: str, *args: object) -> str:
        assert "DELETE FROM promo_codes" in query
        if self.redeemed:
            raise asyncpg.ForeignKeyViolationError
        record = self.records.pop(cast_uuid(args[0]), None)
        if record is None:
            return "DELETE 0"
        self.deleted_ids.append(args[0])
        return "DELETE 1"


def cast_uuid(value: object) -> UUID:
    assert isinstance(value, UUID)
    return value


def admin_client_request(
    monkeypatch: Any,
    pool: AdminPromoPool,
    method: str,
    path: str,
    **kwargs: Any,
) -> Any:
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin_authenticated=True)
    try:
        with TestClient(app) as client:
            return client.request(method, f"/api/v1/admin/promo-codes{path}", **kwargs)
    finally:
        app.dependency_overrides.clear()


def test_admin_creates_promo_code_with_normalised_code(monkeypatch: Any) -> None:
    pool = AdminPromoPool()

    response = admin_client_request(
        monkeypatch,
        pool,
        "POST",
        "",
        json={
            "code": " winter-25 ",
            "discount_type": "percent",
            "discount_value": "25",
            "max_discount_amount": "15.00",
            "min_subtotal": "20.00",
            "starts_at": "2026-12-01T00:00:00Z",
            "ends_at": "2027-01-01T00:00:00Z",
            "max_redemptions": 100,
            "max_redemptions_per_user": 1,
            "description": "Winter campaign",
        },
    )

    assert response.status_code == 201
    assert response.json()["code"] == "WINTER-25"
    assert response.json()["redemption_count"] == 0
    assert response.json()["is_active"] is True
    assert pool.insert_args is not None
    assert pool.insert_args[:3] == ("WINTER-25", "percent", Decimal("25"))
    assert pool.insert_args[7:10] == (100, 1, True)


@pytest.mark.parametrize(
    "payload",
    [
        {"code": "AB", "discount_type": "fixed", "discount_value": "5"},
        {"code": "BAD CODE", "discount_type": "fixed", "discount_value": "5"},
        {"code": "SPRING", "discount_type": "percent", "discount_value": "120"},
        {"code": "SPRING", "discount_type": "fixed", "discount_value": "0"},
        {
            "code": "SPRING",
            "discount_type": "fixed",
            "discount_value": "5",
            "max_discount_amount": "3",
        },
        {
            "code": "SPRING",
            "discount_type": "fixed",
            "discount_value": "5",
            "starts_at": "2026-12-01T00:00:00Z",
            "ends_at": "2026-11-01T00:00:00Z",
        },
        {
            "code": "SPRING",
            "discount_type": "fixed",
            "discount_value": "5",
            "starts_at": "2026-12-01T00:00:00",
        },
        {"code": "SPRING", "discount_type": "fixed", "discount_value": "5", "max_redemptions": 0},
        {"code": "SPRING", "discount_type": "bogo", "discount_value": "5"},
    ],
)
def test_admin_create_rejects_invalid_settings(
    monkeypatch: Any,
    payload: dict[str, object],
) -> None:
    pool = AdminPromoPool()

    response = admin_client_request(monkeypatch, pool, "POST", "", json=payload)

    assert response.status_code == 422
    assert pool.insert_args is None


def test_admin_create_rejects_duplicate_code(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record())

    response = admin_client_request(
        monkeypatch,
        pool,
        "POST",
        "",
        json={"code": "save10", "discount_type": "fixed", "discount_value": "5"},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Promo code already exists"}


def test_admin_lists_and_filters_promo_codes(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record(redemption_count=4))

    response = admin_client_request(
        monkeypatch, pool, "GET", "", params={"is_active": "true", "page": 2, "limit": 10}
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["page"] == 2
    assert response.json()["items"][0]["code"] == "SAVE10"
    assert response.json()["items"][0]["redemption_count"] == 4
    assert pool.count_query is not None and "pc.is_active = $1" in pool.count_query
    assert pool.count_args == (True,)
    assert pool.list_args == (True, 10, 10)
    assert pool.list_query is not None and "ro.status <> 'cancelled'" in pool.list_query


def test_admin_list_without_filter(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record())

    response = admin_client_request(monkeypatch, pool, "GET", "")

    assert response.status_code == 200
    assert pool.count_query is not None and "WHERE" not in pool.count_query
    assert pool.list_args == (100, 0)


def test_admin_reads_promo_code_or_returns_not_found(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record(redemption_count=2))

    found = admin_client_request(monkeypatch, pool, "GET", f"/{PROMO_CODE_ID}")
    missing = admin_client_request(monkeypatch, pool, "GET", f"/{OTHER_PROMO_CODE_ID}")

    assert found.status_code == 200
    assert found.json()["redemption_count"] == 2
    assert found.json()["description"] == "Winter campaign"
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Promo code not found"}


def test_admin_partially_updates_promo_code(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record())

    response = admin_client_request(
        monkeypatch,
        pool,
        "PATCH",
        f"/{PROMO_CODE_ID}",
        json={"is_active": False, "code": "save15", "max_redemptions": None},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert response.json()["code"] == "SAVE15"
    assert response.json()["max_redemptions"] is None
    assert response.json()["discount_value"] == "10.00"
    assert pool.update_query is not None
    set_clause = pool.update_query.split("SET", 1)[1].split("WHERE", 1)[0]
    assert "discount_value" not in set_clause
    assert pool.update_args == ("SAVE15", None, False, PROMO_CODE_ID)


@pytest.mark.parametrize(
    ("stored", "payload", "status_code"),
    [
        # Switching to fixed while the stored percent code still has a cap.
        ({"max_discount_amount": Decimal("5.00")}, {"discount_type": "fixed"}, 422),
        # Raising the value of a stored percent code above 100.
        ({}, {"discount_value": "150"}, 422),
        # Moving the end before the stored start.
        (
            {"starts_at": datetime(2026, 12, 1, tzinfo=UTC)},
            {"ends_at": "2026-11-01T00:00:00Z"},
            422,
        ),
        ({}, {"code": None}, 422),
        ({}, {"is_active": None}, 422),
        ({}, {}, 422),
        # Switching to fixed and clearing the cap in one request is valid.
        (
            {"max_discount_amount": Decimal("5.00")},
            {"discount_type": "fixed", "discount_value": "150", "max_discount_amount": None},
            200,
        ),
    ],
)
def test_admin_update_validates_the_merged_settings(
    monkeypatch: Any,
    stored: dict[str, object],
    payload: dict[str, object],
    status_code: int,
) -> None:
    pool = AdminPromoPool(promo_code_record(**stored))

    response = admin_client_request(monkeypatch, pool, "PATCH", f"/{PROMO_CODE_ID}", json=payload)

    assert response.status_code == status_code
    if status_code == 422:
        assert pool.update_query is None


def test_admin_update_rejects_duplicate_code_and_missing_promo_code(monkeypatch: Any) -> None:
    pool = AdminPromoPool(
        promo_code_record(),
        promo_code_record(id=OTHER_PROMO_CODE_ID, code="OTHER5"),
    )

    duplicate = admin_client_request(
        monkeypatch, pool, "PATCH", f"/{PROMO_CODE_ID}", json={"code": "other5"}
    )
    missing = admin_client_request(
        monkeypatch,
        pool,
        "PATCH",
        "/80000000-0000-0000-0000-000000000099",
        json={"is_active": False},
    )

    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Promo code already exists"}
    assert missing.status_code == 404


def test_admin_deletes_unused_promo_code(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record())

    deleted = admin_client_request(monkeypatch, pool, "DELETE", f"/{PROMO_CODE_ID}")
    missing = admin_client_request(monkeypatch, pool, "DELETE", f"/{PROMO_CODE_ID}")

    assert deleted.status_code == 204
    assert pool.deleted_ids == [PROMO_CODE_ID]
    assert missing.status_code == 404


def test_admin_cannot_delete_redeemed_promo_code(monkeypatch: Any) -> None:
    pool = AdminPromoPool(promo_code_record(redemption_count=1), redeemed=True)

    response = admin_client_request(monkeypatch, pool, "DELETE", f"/{PROMO_CODE_ID}")

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Promo code has been used in orders; deactivate it instead"
    }
    assert PROMO_CODE_ID in pool.records


def test_admin_promo_codes_require_admin_authentication(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, AdminPromoPool(), authenticated=False)
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/promo-codes")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
