import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.apps.admin import auth as admin_auth_module
from backend.apps.checkout import service as checkout_service
from backend.apps.notifications.tasks import notify_order_placed, notify_order_status_changed
from backend.config.database import get_pool
from fastapi.testclient import TestClient

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
ADDRESS_ID = UUID("60000000-0000-0000-0000-000000000001")
ORDER_ID = UUID("70000000-0000-0000-0000-000000000001")
ORDER_ITEM_ID = UUID("71000000-0000-0000-0000-000000000001")
DELETED_PRODUCT_ORDER_ITEM_ID = UUID("71000000-0000-0000-0000-000000000002")
PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000001")
PROMO_CODE_ID = UUID("80000000-0000-0000-0000-000000000001")
IMAGE_URL = "https://cdn.example.test/products/bowl.jpg"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
REQUESTED_DELIVERY_AT = datetime(2026, 9, 3, 14, 0, tzinfo=UTC)
DELIVERY_LATITUDE = Decimal("40.181100")
DELIVERY_LONGITUDE = Decimal("44.513600")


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


def localized_title() -> dict[str, str]:
    return {
        "HY-AM": "Միջերկրածովյան բոուլ",
        "EN-US": "Mediterranean Bowl",
        "RU-RU": "Средиземноморский боул",
    }


def order_record(
    *,
    status: str = "pending",
    payment_method: str = "cash_on_delivery",
    request_fingerprint: str = "a" * 64,
    requested_delivery_at: datetime | None = REQUESTED_DELIVERY_AT,
    email_language: str = "EN-US",
    promo_code: str | None = None,
    discount_amount: Decimal = Decimal("0.00"),
) -> dict[str, object]:
    subtotal = Decimal("25.98")
    delivery_fee = Decimal("0.00")
    return {
        "id": ORDER_ID,
        "order_number": "NFUX6Q8N6LD",
        "user_id": USER_ID,
        "status": status,
        "email_language": email_language,
        "payment_method": payment_method,
        "payment_status": "unpaid",
        "subtotal": subtotal,
        "promo_code": promo_code,
        "discount_amount": discount_amount,
        "delivery_fee": delivery_fee,
        "total": subtotal - discount_amount + delivery_fee,
        "currency": "USD",
        "customer_first_name": "Jane",
        "customer_last_name": "Doe",
        "customer_email": "jane@example.com",
        "contact_phone": "+37499123456",
        "delivery_address_id": ADDRESS_ID,
        "delivery_country": "Armenia",
        "delivery_region": "Yerevan",
        "delivery_city": "Yerevan",
        "delivery_street": "Northern Avenue",
        "delivery_building_number": "10/1",
        "delivery_entrance": "2",
        "delivery_floor": "5",
        "delivery_apartment": "17",
        "delivery_latitude": DELIVERY_LATITUDE,
        "delivery_longitude": DELIVERY_LONGITUDE,
        "delivery_formatted_address": "Armenia, Yerevan, Northern Avenue, 10/1",
        "delivery_location_source": "yandex",
        "requested_delivery_at": requested_delivery_at,
        "delivery_notes": "Call on arrival",
        "request_fingerprint": request_fingerprint,
        "created_at": NOW,
        "updated_at": NOW,
    }


def order_item_record() -> dict[str, object]:
    return {
        "id": ORDER_ITEM_ID,
        "product_id": PRODUCT_ID,
        "product_slug": "mediterranean-bowl",
        "product_title": json.dumps(localized_title()),
        "unit_price": Decimal("12.99"),
        "quantity": 2,
        "line_total": Decimal("25.98"),
        "image_url": IMAGE_URL,
    }


def deleted_product_order_item_record() -> dict[str, object]:
    return {
        "id": DELETED_PRODUCT_ORDER_ITEM_ID,
        "product_id": None,
        "product_slug": "retired-salad",
        "product_title": json.dumps(localized_title()),
        "unit_price": Decimal("9.50"),
        "quantity": 1,
        "line_total": Decimal("9.50"),
        "image_url": None,
    }


def status_event_record(status: str, minutes_after_order: int = 0) -> dict[str, object]:
    return {"status": status, "created_at": NOW + timedelta(minutes=minutes_after_order)}


def promo_code_terms(**changes: object) -> dict[str, object]:
    terms: dict[str, object] = {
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
    terms.update(changes)
    return terms


class AsyncContext:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, *_args: object) -> None:
        return None


class CheckoutPool:
    def __init__(
        self,
        *,
        empty: bool = False,
        address_exists: bool = True,
        requested_delivery_at: datetime | None = REQUESTED_DELIVERY_AT,
        promo_code: dict[str, object] | None = None,
        redemption_count: int = 0,
        user_redemption_count: int = 0,
    ) -> None:
        self.empty = empty
        self.address_exists = address_exists
        self.requested_delivery_at = requested_delivery_at
        self.promo_code = promo_code
        self.redemption_count = redemption_count
        self.user_redemption_count = user_redemption_count
        self.promo_lookups: list[tuple[str, tuple[object, ...]]] = []
        self.statements: list[str] = []
        self.redemptions: list[tuple[object, ...]] = []
        self.order_insert_args: tuple[object, ...] = ()
        self.stored_order: dict[str, object] | None = None
        self.idempotency_key: str | None = None
        self.order_insert_count = 0
        self.cart_read_count = 0
        self.deleted_product_ids: list[UUID] | None = None
        self.advisory_lock_count = 0
        self.status_events: list[dict[str, object]] = []
        self.order_items_query: str | None = None

    def acquire(self) -> AsyncContext:
        return AsyncContext(self)

    def transaction(self) -> AsyncContext:
        return AsyncContext(self)

    async def fetchval(self, query: str, *args: object) -> None:
        assert "pg_advisory_xact_lock" in query
        assert args == (str(USER_ID),)
        self.advisory_lock_count += 1

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "o.idempotency_key" in query:
            assert args[0] == USER_ID
            if self.idempotency_key == args[1]:
                return self.stored_order
            return None
        if "FROM promo_codes AS pc" in query:
            self.statements.append("lock_promo_code")
            self.promo_lookups.append((query, args))
            if self.promo_code is None or self.promo_code["code"] != args[0]:
                return None
            return self.promo_code
        if "FROM promo_code_redemptions AS r" in query:
            self.statements.append("count_redemptions")
            assert args == (PROMO_CODE_ID, USER_ID)
            assert "o.status <> 'cancelled'" in query
            return {
                "redemption_count": self.redemption_count,
                "user_redemption_count": self.user_redemption_count,
            }
        if "FROM user_addresses AS a" in query:
            assert args == (ADDRESS_ID, USER_ID)
            if not self.address_exists:
                return None
            return {
                "id": ADDRESS_ID,
                "country": "Armenia",
                "region": "Yerevan",
                "city": "Yerevan",
                "street": "Northern Avenue",
                "building_number": "10/1",
                "entrance": "2",
                "floor": "5",
                "apartment": "17",
                "latitude": DELIVERY_LATITUDE,
                "longitude": DELIVERY_LONGITUDE,
                "formatted_address": "Armenia, Yerevan, Northern Avenue, 10/1",
                "location_source": "yandex",
                "first_name": "Jane",
                "last_name": "Doe",
                "email": "jane@example.com",
            }
        if "INSERT INTO orders" in query:
            assert args[0] == USER_ID
            assert args[1] in {"cash_on_delivery", "pos"}
            assert args[2] == Decimal("25.98")
            assert args[3] == "USD"
            assert args[8] == ADDRESS_ID
            assert args[16] == "17"
            assert args[17] == DELIVERY_LATITUDE
            assert args[18] == DELIVERY_LONGITUDE
            assert args[19] == "Armenia, Yerevan, Northern Avenue, 10/1"
            assert args[20] == "yandex"
            assert args[21] == self.requested_delivery_at
            assert args[23] == "checkout-attempt-1"
            assert args[25] in {"EN-US", "HY-AM", "RU-RU"}
            assert args[29] == Decimal("0.00")
            self.statements.append("insert_order")
            self.order_insert_args = args
            self.idempotency_key = str(args[23])
            self.stored_order = order_record(
                payment_method=str(args[1]),
                request_fingerprint=str(args[24]),
                requested_delivery_at=args[21],  # type: ignore[arg-type]
                email_language=str(args[25]),
                promo_code=args[27],  # type: ignore[arg-type]
                discount_amount=args[28],  # type: ignore[arg-type]
            )
            self.order_insert_count += 1
            return self.stored_order
        raise AssertionError(f"Unexpected query: {query}")

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "INSERT INTO order_status_events" in query:
            assert args == (ORDER_ID, "pending", NOW)
            event = {"status": args[1], "created_at": args[2]}
            self.status_events.append(event)
            return [event]
        if "FROM order_status_events AS e" in query:
            assert args == (ORDER_ID,)
            return list(self.status_events)
        if "FROM user_cart_items AS ci" in query:
            assert args == (USER_ID,)
            assert "FOR UPDATE OF ci" in query
            assert "FOR SHARE OF p" in query
            self.cart_read_count += 1
            if self.empty:
                return []
            return [
                {
                    "product_id": PRODUCT_ID,
                    "quantity": 2,
                    "slug": "mediterranean-bowl",
                    "title": json.dumps(localized_title()),
                    "price": Decimal("12.99"),
                }
            ]
        if "INSERT INTO order_items" in query:
            assert args[0] == ORDER_ID
            assert args[1] == [PRODUCT_ID]
            assert args[4] == [Decimal("12.99")]
            assert args[5] == [2]
            self.order_items_query = query
            return [order_item_record()]
        if "FROM order_items AS oi" in query:
            assert args == (ORDER_ID,)
            return [order_item_record()]
        raise AssertionError(f"Unexpected query: {query}")

    async def execute(self, query: str, *args: object) -> str:
        if "INSERT INTO promo_code_redemptions" in query:
            self.statements.append("insert_redemption")
            self.redemptions.append(args)
            return "INSERT 0 1"
        assert "DELETE FROM user_cart_items" in query
        assert args[0] == USER_ID
        self.deleted_product_ids = list(args[1])  # type: ignore[arg-type]
        return "DELETE 1"


class OrderPool:
    def __init__(self, **order_changes: Any) -> None:
        self.order_changes = order_changes
        self.count_query: str | None = None
        self.count_args: tuple[object, ...] | None = None
        self.list_query: str | None = None
        self.list_args: tuple[object, ...] | None = None
        self.detail_query: str | None = None
        self.detail_args: tuple[object, ...] | None = None
        self.items_query: str | None = None
        self.status_events_query: str | None = None

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "count(*) AS total" in query:
            self.count_query = query
            self.count_args = args
            return {"total": 1}
        if "FROM orders AS o" in query:
            self.detail_query = query
            self.detail_args = args
            return order_record(payment_method="pos", **self.order_changes)
        raise AssertionError(f"Unexpected query: {query}")

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "FROM orders AS o" in query:
            self.list_query = query
            self.list_args = args
            return [
                {
                    **order_record(payment_method="pos", **self.order_changes),
                    "item_count": 3,
                    "preview_image_urls": [IMAGE_URL],
                }
            ]
        if "FROM order_items AS oi" in query:
            assert args == (ORDER_ID,)
            self.items_query = query
            return [order_item_record(), deleted_product_order_item_record()]
        if "FROM order_status_events AS e" in query:
            assert args == (ORDER_ID,)
            self.status_events_query = query
            return [status_event_record("pending"), status_event_record("preparing", 15)]
        raise AssertionError(f"Unexpected query: {query}")


class UpdateOrderStatusPool:
    def __init__(self, *, order_exists: bool = True) -> None:
        self.order_exists = order_exists
        self.updated_statuses: list[str] = []
        self.current_status = "pending"
        self.status_events = [status_event_record("pending")]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "FROM orders AS o" in query:
            assert args == (ORDER_ID,)
            return order_record(status=self.current_status) if self.order_exists else None
        assert "UPDATE orders AS o" in query
        assert "SET status = $1" in query
        assert "o.status IS DISTINCT FROM $1" in query
        # The event is written by the same statement, from the rows the update changed.
        assert "INSERT INTO order_status_events" in query
        assert "FROM updated_order" in query
        assert args[1] == ORDER_ID
        if not self.order_exists:
            return None

        updated_status = str(args[0])
        if updated_status == self.current_status:
            return None
        self.current_status = updated_status
        self.updated_statuses.append(updated_status)
        self.status_events.append(status_event_record(updated_status, len(self.status_events)))
        return order_record(status=updated_status)

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert args == (ORDER_ID,)
        if "FROM order_status_events AS e" in query:
            return list(self.status_events)
        assert "FROM order_items AS oi" in query
        return [order_item_record()]


def configure_test_app(
    monkeypatch: Any,
    pool: object,
    *,
    authenticated: bool = True,
    admin_authenticated: bool = False,
    enqueued_email_order_ids: list[tuple[UUID, str]] | None = None,
    enqueued_statuses: list[tuple[UUID, str]] | None = None,
) -> Any:
    from backend.apps.orders.service import send_order_status_email
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    monkeypatch.setattr(notify_order_placed, "delay", lambda order_id: None)
    monkeypatch.setattr(notify_order_status_changed, "delay", lambda order_id, status: None)
    monkeypatch.setattr(
        checkout_service.send_order_preparing_email,
        "delay",
        lambda order_id, language: (
            enqueued_email_order_ids.append((UUID(order_id), language))
            if enqueued_email_order_ids is not None
            else None
        ),
    )
    monkeypatch.setattr(
        send_order_status_email,
        "delay",
        lambda order_id, status: (
            enqueued_statuses.append((UUID(order_id), status))
            if enqueued_statuses is not None
            else None
        ),
    )
    app.dependency_overrides[get_pool] = lambda: pool
    if authenticated:
        app.dependency_overrides[get_current_user] = current_user
    if admin_authenticated:
        app.dependency_overrides[admin_auth_module.admin_auth] = lambda: (
            admin_auth_module.AdminUser(
                id=ADMIN_ID,
                username="admin@mail.com",
                token_version=1,
            )
        )
    return app


def place_order_payload(**changes: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "address_id": str(ADDRESS_ID),
        "payment_method": "cash_on_delivery",
        "contact_phone": "+37499123456",
        "requested_delivery_at": "2026-09-03T14:00:00Z",
        "delivery_notes": "Call on arrival",
    }
    payload.update(changes)
    return payload


def test_place_order_snapshots_server_totals_clears_cart_and_replays_safely(
    monkeypatch: Any,
) -> None:
    pool = CheckoutPool()
    enqueued_email_order_ids: list[tuple[UUID, str]] = []
    app = configure_test_app(
        monkeypatch,
        pool,
        enqueued_email_order_ids=enqueued_email_order_ids,
    )

    try:
        with TestClient(app) as client:
            first_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1", "X-Locale": "hy"},
                json=place_order_payload(),
            )
            replay_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(),
            )
    finally:
        app.dependency_overrides.clear()

    assert first_response.status_code == 201
    assert replay_response.status_code == 201
    assert first_response.json() == replay_response.json()
    assert first_response.json()["order_number"] == "NFUX6Q8N6LD"
    assert first_response.json()["subtotal"] == "25.98"
    assert first_response.json()["payment_status"] == "unpaid"
    assert first_response.json()["requested_delivery_at"] == "2026-09-03T14:00:00Z"
    assert first_response.json()["delivery_address"]["formatted_address"] == (
        "Armenia, Yerevan, Northern Avenue, 10/1"
    )
    assert first_response.json()["delivery_address"]["location"] == {
        "latitude": 40.1811,
        "longitude": 44.5136,
    }
    assert first_response.json()["delivery_address"]["apartment"] == "17"
    assert first_response.json()["items"][0]["product_title"]["EN-US"] == ("Mediterranean Bowl")
    assert pool.order_insert_count == 1
    assert pool.cart_read_count == 1
    assert pool.deleted_product_ids == [PRODUCT_ID]
    assert pool.advisory_lock_count == 2
    assert enqueued_email_order_ids == [(ORDER_ID, "HY-AM")]
    assert pool.stored_order is not None and pool.stored_order["email_language"] == "HY-AM"
    assert first_response.json()["status_history"] == [
        {"status": "pending", "created_at": "2026-01-01T00:00:00Z"}
    ]
    assert first_response.json()["item_count"] == 2
    assert first_response.json()["preview_image_urls"] == [IMAGE_URL]
    # The replay reads the stored history instead of recording the pending step again.
    assert pool.status_events == [{"status": "pending", "created_at": NOW}]
    assert pool.order_items_query is not None
    assert "LEFT JOIN products AS p ON p.id = oi.product_id" in pool.order_items_query


def test_checkout_uses_accept_language_for_order_email(monkeypatch: Any) -> None:
    pool = CheckoutPool()
    enqueued_email_order_ids: list[tuple[UUID, str]] = []
    app = configure_test_app(
        monkeypatch,
        pool,
        enqueued_email_order_ids=enqueued_email_order_ids,
    )

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/checkout/orders",
                headers={
                    "Idempotency-Key": "checkout-attempt-1",
                    "Accept-Language": "ru-RU, en;q=0.8",
                },
                json=place_order_payload(),
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert enqueued_email_order_ids == [(ORDER_ID, "RU-RU")]
    assert pool.stored_order is not None and pool.stored_order["email_language"] == "RU-RU"


def test_place_order_rejects_requested_delivery_at_without_timezone(monkeypatch: Any) -> None:
    pool = CheckoutPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(requested_delivery_at="2026-09-03T14:00:00"),
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert pool.order_insert_count == 0


def test_place_order_accepts_null_requested_delivery_at_for_asap(monkeypatch: Any) -> None:
    pool = CheckoutPool(requested_delivery_at=None)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(requested_delivery_at=None),
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["requested_delivery_at"] is None


def test_place_order_rejects_reusing_key_for_different_request(monkeypatch: Any) -> None:
    pool = CheckoutPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            first_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(),
            )
            conflict_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(delivery_notes="Leave at the door"),
            )
    finally:
        app.dependency_overrides.clear()

    assert first_response.status_code == 201
    assert conflict_response.status_code == 409
    assert "different request" in conflict_response.json()["detail"]
    assert pool.order_insert_count == 1


def test_place_order_validates_supported_payment_address_cart_and_headers(
    monkeypatch: Any,
) -> None:
    pool = CheckoutPool(empty=True)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            online_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(payment_method="online_payment"),
            )
            missing_key_response = client.post(
                "/api/v1/checkout/orders",
                json=place_order_payload(),
            )
            empty_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(),
            )
    finally:
        app.dependency_overrides.clear()

    assert online_response.status_code == 422
    assert missing_key_response.status_code == 422
    assert empty_response.status_code == 409
    assert empty_response.json() == {"detail": "Cannot place an order with an empty cart"}

    address_pool = CheckoutPool(address_exists=False)
    app = configure_test_app(monkeypatch, address_pool)
    try:
        with TestClient(app) as client:
            address_response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(),
            )
    finally:
        app.dependency_overrides.clear()

    assert address_response.status_code == 404
    assert address_response.json() == {"detail": "Delivery address not found"}


def test_checkout_requires_authentication(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, CheckoutPool(), authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/checkout/orders",
                headers={"Idempotency-Key": "checkout-attempt-1"},
                json=place_order_payload(),
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_user_order_history_is_scoped_and_detail_keeps_snapshots(monkeypatch: Any) -> None:
    pool = OrderPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            list_response = client.get("/api/v1/orders?status=pending&page=2&limit=10")
            detail_response = client.get(f"/api/v1/orders/{ORDER_ID}")
    finally:
        app.dependency_overrides.clear()

    assert list_response.status_code == 200
    assert list_response.json()["total"] == 1
    assert list_response.json()["items"][0]["payment_method"] == "pos"
    assert list_response.json()["items"][0]["item_count"] == 3
    assert list_response.json()["items"][0]["preview_image_urls"] == [IMAGE_URL]
    assert "status_history" not in list_response.json()["items"][0]
    assert pool.count_query is not None and "o.user_id = $1" in pool.count_query
    assert pool.count_args == (USER_ID, "pending")
    assert pool.list_args == (USER_ID, "pending", 10, 10)
    assert detail_response.status_code == 200
    assert detail_response.json()["delivery_address"]["street"] == "Northern Avenue"
    assert detail_response.json()["delivery_address"]["location"] == {
        "latitude": 40.1811,
        "longitude": 44.5136,
    }
    assert pool.detail_query is not None and "o.user_id = $2" in pool.detail_query
    assert pool.detail_args == (ORDER_ID, USER_ID)
    assert detail_response.json()["status_history"] == [
        {"status": "pending", "created_at": "2026-01-01T00:00:00Z"},
        {"status": "preparing", "created_at": "2026-01-01T00:15:00Z"},
    ]
    assert pool.status_events_query is not None
    assert "ORDER BY e.created_at, e.id" in pool.status_events_query
    # Quantities of every item count; the deleted product has no thumbnail.
    assert detail_response.json()["item_count"] == 3
    assert detail_response.json()["preview_image_urls"] == [IMAGE_URL]
    assert len(detail_response.json()["items"]) == 2


def test_order_list_counts_items_and_previews_images_in_one_query(monkeypatch: Any) -> None:
    pool = OrderPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/orders")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.list_query is not None
    list_query = " ".join(pool.list_query.split())
    assert "CROSS JOIN LATERAL" in list_query
    assert "coalesce(sum(oi.quantity), 0)::integer AS item_count" in list_query
    assert "ORDER BY oi.position" in list_query
    assert "FILTER (WHERE p.images -> 0 ->> 'url' IS NOT NULL)" in list_query
    assert ")[1:3]" in list_query
    assert "LEFT JOIN products AS p ON p.id = oi.product_id" in list_query
    assert "WHERE oi.order_id = o.id" in list_query
    assert pool.items_query is None
    assert pool.status_events_query is None


def test_admin_can_see_all_orders_and_filter_them(monkeypatch: Any) -> None:
    pool = OrderPool()
    app = configure_test_app(monkeypatch, pool, admin_authenticated=True)

    try:
        with TestClient(app) as client:
            list_response = client.get("/api/v1/admin/orders?status=pending&payment_method=pos")
            detail_response = client.get(f"/api/v1/admin/orders/{ORDER_ID}")
    finally:
        app.dependency_overrides.clear()

    assert list_response.status_code == 200
    assert list_response.json()["items"][0]["customer_email"] == "jane@example.com"
    assert pool.count_query is not None and "o.user_id" not in pool.count_query
    assert pool.count_args == ("pending", "pos")
    assert pool.list_args == ("pending", "pos", 100, 0)
    assert detail_response.status_code == 200
    assert pool.detail_query is not None and "o.user_id =" not in pool.detail_query
    assert pool.detail_args == (ORDER_ID,)


def test_admin_can_switch_order_fulfillment_status(monkeypatch: Any) -> None:
    pool = UpdateOrderStatusPool()
    enqueued_statuses: list[tuple[UUID, str]] = []
    app = configure_test_app(
        monkeypatch, pool, admin_authenticated=True, enqueued_statuses=enqueued_statuses
    )

    try:
        with TestClient(app) as client:
            responses = [
                client.patch(
                    f"/api/v1/admin/orders/{ORDER_ID}/status",
                    json={"status": order_status},
                )
                for order_status in ("preparing", "out_for_delivery", "delivered")
            ]
    finally:
        app.dependency_overrides.clear()

    assert [response.status_code for response in responses] == [200, 200, 200]
    assert [response.json()["status"] for response in responses] == [
        "preparing",
        "out_for_delivery",
        "delivered",
    ]
    assert pool.updated_statuses == ["preparing", "out_for_delivery", "delivered"]
    assert enqueued_statuses == [
        (ORDER_ID, "preparing"),
        (ORDER_ID, "out_for_delivery"),
        (ORDER_ID, "delivered"),
    ]
    assert [
        [event["status"] for event in response.json()["status_history"]] for response in responses
    ] == [
        ["pending", "preparing"],
        ["pending", "preparing", "out_for_delivery"],
        ["pending", "preparing", "out_for_delivery", "delivered"],
    ]


def test_admin_repeating_status_does_not_send_another_email(monkeypatch: Any) -> None:
    pool = UpdateOrderStatusPool()
    enqueued_statuses: list[tuple[UUID, str]] = []
    app = configure_test_app(
        monkeypatch, pool, admin_authenticated=True, enqueued_statuses=enqueued_statuses
    )

    try:
        with TestClient(app) as client:
            responses = [
                client.patch(
                    f"/api/v1/admin/orders/{ORDER_ID}/status",
                    json={"status": "preparing"},
                )
                for _ in range(2)
            ]
    finally:
        app.dependency_overrides.clear()

    assert [response.status_code for response in responses] == [200, 200]
    assert pool.updated_statuses == ["preparing"]
    assert enqueued_statuses == [(ORDER_ID, "preparing")]
    assert [event["status"] for event in pool.status_events] == ["pending", "preparing"]
    assert responses[0].json()["status_history"] == responses[1].json()["status_history"]
    assert responses[1].json()["status_history"] == [
        {"status": "pending", "created_at": "2026-01-01T00:00:00Z"},
        {"status": "preparing", "created_at": "2026-01-01T00:01:00Z"},
    ]


def test_admin_order_status_update_rejects_other_statuses(monkeypatch: Any) -> None:
    pool = UpdateOrderStatusPool()
    app = configure_test_app(monkeypatch, pool, admin_authenticated=True)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/orders/{ORDER_ID}/status",
                json={"status": "pending"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert pool.updated_statuses == []


def test_admin_order_status_update_returns_not_found(monkeypatch: Any) -> None:
    app = configure_test_app(
        monkeypatch,
        UpdateOrderStatusPool(order_exists=False),
        admin_authenticated=True,
    )

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/orders/{ORDER_ID}/status",
                json={"status": "preparing"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Order not found"}


def place_order_request(client: TestClient, **changes: object) -> Any:
    return client.post(
        "/api/v1/checkout/orders",
        headers={"Idempotency-Key": "checkout-attempt-1"},
        json=place_order_payload(**changes),
    )


def test_place_order_with_promo_code_stores_discount_and_redeems_once(
    monkeypatch: Any,
) -> None:
    pool = CheckoutPool(promo_code=promo_code_terms())
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            first_response = place_order_request(client, promo_code=" save10 ")
            replay_response = place_order_request(client, promo_code="SAVE10")
    finally:
        app.dependency_overrides.clear()

    assert first_response.status_code == 201
    assert replay_response.status_code == 201
    assert first_response.json() == replay_response.json()
    # 10% of 25.98 is 2.598, rounded half up to 2.60; delivery is not discounted.
    assert first_response.json()["promo_code"] == "SAVE10"
    assert first_response.json()["discount_amount"] == "2.60"
    assert first_response.json()["subtotal"] == "25.98"
    assert first_response.json()["total"] == "23.38"
    assert pool.order_insert_args[26] == PROMO_CODE_ID
    assert pool.order_insert_args[27] == "SAVE10"
    assert pool.order_insert_args[28] == Decimal("2.60")
    assert pool.redemptions == [(PROMO_CODE_ID, USER_ID, ORDER_ID, Decimal("2.60"))]
    # The code row is locked first, then redemptions are counted in a separate statement.
    lookup_query, lookup_args = pool.promo_lookups[0]
    assert "FOR UPDATE OF pc" in lookup_query
    assert lookup_args == ("SAVE10",)
    assert pool.statements == [
        "lock_promo_code",
        "count_redemptions",
        "insert_order",
        "insert_redemption",
    ]
    # The replay returns the stored order without validating or redeeming the code again.
    assert pool.order_insert_count == 1
    assert len(pool.promo_lookups) == 1


def test_place_order_without_promo_code_has_no_discount(monkeypatch: Any) -> None:
    pool = CheckoutPool(promo_code=promo_code_terms())
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = place_order_request(client, promo_code="  ")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["promo_code"] is None
    assert response.json()["discount_amount"] == "0.00"
    assert response.json()["total"] == "25.98"
    assert pool.order_insert_args[26:29] == (None, None, Decimal("0.00"))
    assert pool.promo_lookups == []
    assert pool.redemptions == []


def test_request_fingerprint_includes_promo_code_only_when_present() -> None:
    from backend.apps.orders.schemas import PlaceOrderRequest

    without_code = PlaceOrderRequest.model_validate(place_order_payload())
    blank_code = PlaceOrderRequest.model_validate(place_order_payload(promo_code=""))
    lower_code = PlaceOrderRequest.model_validate(place_order_payload(promo_code="save10"))
    upper_code = PlaceOrderRequest.model_validate(place_order_payload(promo_code="SAVE10"))
    other_code = PlaceOrderRequest.model_validate(place_order_payload(promo_code="OTHER5"))
    fingerprint = checkout_service.request_fingerprint

    assert fingerprint(without_code) == fingerprint(blank_code)
    assert fingerprint(lower_code) == fingerprint(upper_code)
    assert fingerprint(without_code) != fingerprint(upper_code)
    assert fingerprint(upper_code) != fingerprint(other_code)


def test_place_order_rejects_reusing_key_with_different_promo_code(monkeypatch: Any) -> None:
    pool = CheckoutPool(promo_code=promo_code_terms())
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            first_response = place_order_request(client, promo_code="SAVE10")
            other_code_response = place_order_request(client, promo_code="OTHER5")
            no_code_response = place_order_request(client)
    finally:
        app.dependency_overrides.clear()

    assert first_response.status_code == 201
    assert other_code_response.status_code == 409
    assert no_code_response.status_code == 409
    assert "different request" in other_code_response.json()["detail"]
    assert pool.order_insert_count == 1
    assert len(pool.redemptions) == 1


@pytest.mark.parametrize(
    ("terms", "redemption_count", "user_redemption_count", "status_code", "code"),
    [
        ({"max_redemptions": 5}, 5, 0, 422, "promo_code_limit_reached"),
        ({"max_redemptions_per_user": 1}, 3, 1, 422, "promo_code_user_limit_reached"),
        ({"is_active": False}, 0, 0, 422, "promo_code_inactive"),
        ({"code": "OTHER5"}, 0, 0, 404, "promo_code_not_found"),
    ],
)
def test_place_order_rejects_unusable_promo_code_without_creating_an_order(
    monkeypatch: Any,
    terms: dict[str, object],
    redemption_count: int,
    user_redemption_count: int,
    status_code: int,
    code: str,
) -> None:
    pool = CheckoutPool(
        promo_code=promo_code_terms(**terms),
        redemption_count=redemption_count,
        user_redemption_count=user_redemption_count,
    )
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = place_order_request(client, promo_code="SAVE10")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == status_code
    assert response.json()["detail"]["code"] == code
    assert pool.order_insert_count == 0
    assert pool.redemptions == []
    assert pool.deleted_product_ids is None


def test_place_order_allows_limited_code_below_its_limits(monkeypatch: Any) -> None:
    pool = CheckoutPool(
        promo_code=promo_code_terms(max_redemptions=5, max_redemptions_per_user=2),
        redemption_count=4,
        user_redemption_count=1,
    )
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = place_order_request(client, promo_code="SAVE10")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert len(pool.redemptions) == 1


def test_order_list_and_detail_show_promo_code_and_discount(monkeypatch: Any) -> None:
    pool = OrderPool(promo_code="SAVE10", discount_amount=Decimal("2.60"))
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            list_response = client.get("/api/v1/orders")
            detail_response = client.get(f"/api/v1/orders/{ORDER_ID}")
    finally:
        app.dependency_overrides.clear()

    assert list_response.status_code == 200
    assert detail_response.status_code == 200
    for order in (list_response.json()["items"][0], detail_response.json()):
        assert order["promo_code"] == "SAVE10"
        assert order["discount_amount"] == "2.60"
        assert order["total"] == "23.38"
    assert pool.list_query is not None and "o.discount_amount" in pool.list_query
    assert pool.detail_query is not None and "o.promo_code" in pool.detail_query
