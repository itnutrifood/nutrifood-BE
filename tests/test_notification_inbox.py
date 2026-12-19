import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.apps.checkout import service as checkout_service
from backend.apps.common.enums import LanguageCode, OrderStatus
from backend.apps.common.pagination import decode_cursor, encode_cursor
from backend.apps.notifications import tasks
from backend.apps.notifications.inbox.messages import ORDER_STATUS_COPY
from backend.apps.orders import service as orders_service
from backend.apps.orders.exceptions import OrderNotFoundError
from backend.apps.orders.schemas import OrderRead, PlaceOrderRequest
from backend.config.celery_app import app as celery_app
from backend.config.database import get_pool
from backend.config.settings import Settings
from fastapi.testclient import TestClient
from firebase_admin import messaging

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
OTHER_USER_ID = UUID("50000000-0000-0000-0000-000000000002")
ORDER_ID = UUID("70000000-0000-0000-0000-000000000001")
NOTIFICATION_ID = UUID("80000000-0000-0000-0000-000000000001")
OTHER_USERS_NOTIFICATION_ID = UUID("80000000-0000-0000-0000-000000000099")
ORDER_NUMBER = "NFUX6Q8N6LD"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
FIREBASE_FID = "firebase-installation-id-at-least-twenty-characters"
FCM_TOKEN = "fcm-registration-token-at-least-twenty-characters"
INBOX_URL = "/api/v1/en-us/notifications/inbox"


def current_user() -> UserIdentity:
    return UserIdentity(
        id=USER_ID,
        firebase_uid="firebase-user-uid",
        first_name="Jane",
        last_name="Doe",
        email="jane@example.com",
        registration_provider="google.com",
        sign_in_provider="google.com",
        roles=frozenset(),
        created_at=NOW,
        updated_at=NOW,
    )


def notification_row(index: int, *, read: bool = False) -> dict[str, object]:
    return {
        "id": UUID(f"80000000-0000-0000-0000-{index:012d}"),
        "kind": "order_status_changed",
        "title": json.dumps(
            {"HY-AM": "Պատվերը ճանապարհին է", "EN-US": "Order on its way", "RU-RU": "Заказ в пути"}
        ),
        "body": json.dumps(
            {
                "HY-AM": f"Ձեր #{ORDER_NUMBER} պատվերը ճանապարհին է։",
                "EN-US": f"Your order #{ORDER_NUMBER} is out for delivery.",
                "RU-RU": f"Ваш заказ №{ORDER_NUMBER} уже в пути.",
            }
        ),
        "data": json.dumps(
            {"order_id": str(ORDER_ID), "order_number": ORDER_NUMBER, "status": "out_for_delivery"}
        ),
        "read_at": NOW + timedelta(hours=1) if read else None,
        "created_at": NOW - timedelta(minutes=index),
    }


class DummyPool:
    async def close(self) -> None:
        return None


class DummyFirebaseLifecycle:
    def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


class InboxPool:
    """Answers inbox queries the way PostgreSQL would for the stored rows."""

    def __init__(
        self,
        rows: list[dict[str, object]] | None = None,
        unread_count: int = 0,
    ) -> None:
        self.rows = rows or []
        self.unread_count = unread_count
        self.owners = {NOTIFICATION_ID: USER_ID, OTHER_USERS_NOTIFICATION_ID: OTHER_USER_ID}
        self.read_ids: list[UUID] = []
        self.fetch_calls: list[tuple[str, tuple[object, ...]]] = []
        self.count_args: tuple[object, ...] | None = None
        self.read_all_args: tuple[object, ...] | None = None

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "FROM user_notifications AS n" in query
        assert "WHERE n.user_id = $1" in query
        assert "ORDER BY n.created_at DESC, n.id DESC" in query
        self.fetch_calls.append((query, args))
        limit = args[-1]
        assert isinstance(limit, int)
        return self.rows[:limit]

    async def fetchval(self, query: str, *args: object) -> object:
        if "SELECT count(*)" in query:
            assert "read_at IS NULL" in query
            self.count_args = args
            return self.unread_count
        if "UPDATE user_notifications" in query:
            assert "WHERE id = $1 AND user_id = $2" in query
            notification_id, user_id = args
            assert isinstance(notification_id, UUID)
            exists = self.owners.get(notification_id) == user_id
            if exists:
                self.read_ids.append(notification_id)
            return exists
        raise AssertionError(f"Unexpected query: {query}")

    async def execute(self, query: str, *args: object) -> str:
        assert "UPDATE user_notifications" in query
        assert "WHERE user_id = $1 AND read_at IS NULL" in query
        self.read_all_args = args
        return "UPDATE 3"


def configure_test_app(monkeypatch: Any, pool: object, *, authenticated: bool = True) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    monkeypatch.setattr(database, "create_firebase_service", lambda: DummyFirebaseLifecycle())
    app.dependency_overrides[get_pool] = lambda: pool
    if authenticated:
        app.dependency_overrides[get_current_user] = current_user
    return app


def test_inbox_lists_current_users_notifications_newest_first_in_path_locale(
    monkeypatch: Any,
) -> None:
    pool = InboxPool(
        rows=[notification_row(1), notification_row(2, read=True), notification_row(3)]
    )
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/ru-ru/notifications/inbox", params={"limit": 2})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["limit"] == 2
    assert [item["id"] for item in body["items"]] == [
        "80000000-0000-0000-0000-000000000001",
        "80000000-0000-0000-0000-000000000002",
    ]
    first, second = body["items"]
    assert first == {
        "id": "80000000-0000-0000-0000-000000000001",
        "kind": "order_status_changed",
        "title": "Заказ в пути",
        "body": f"Ваш заказ №{ORDER_NUMBER} уже в пути.",
        "data": {
            "order_id": str(ORDER_ID),
            "order_number": ORDER_NUMBER,
            "status": "out_for_delivery",
        },
        "is_read": False,
        "read_at": None,
        "created_at": "2025-12-31T23:59:00Z",
    }
    assert second["is_read"] is True
    assert second["read_at"] == "2026-01-01T01:00:00Z"
    assert pool.fetch_calls[0][1] == (USER_ID, 3)
    assert decode_cursor(body["next_cursor"]) == {
        "created_at": "2025-12-31T23:58:00+00:00",
        "notification_id": "80000000-0000-0000-0000-000000000002",
    }


def test_inbox_cursor_continues_after_the_last_item(monkeypatch: Any) -> None:
    pool = InboxPool(rows=[notification_row(3)])
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            first_page = client.get(INBOX_URL, params={"limit": 1})
            pool.rows = [notification_row(3)]
            cursor = encode_cursor(
                {
                    "created_at": datetime(2025, 12, 31, 23, 58, tzinfo=UTC),
                    "notification_id": UUID("80000000-0000-0000-0000-000000000002"),
                }
            )
            next_page = client.get(INBOX_URL, params={"limit": 1, "cursor": cursor})
            invalid_page = client.get(INBOX_URL, params={"cursor": "not-a-cursor"})
    finally:
        app.dependency_overrides.clear()

    assert first_page.status_code == 200
    assert first_page.json()["next_cursor"] is None
    assert next_page.status_code == 200
    query, args = pool.fetch_calls[1]
    assert "(n.created_at, n.id) < ($2, $3)" in query
    assert args == (
        USER_ID,
        datetime(2025, 12, 31, 23, 58, tzinfo=UTC),
        UUID("80000000-0000-0000-0000-000000000002"),
        2,
    )
    assert next_page.json()["items"][0]["title"] == "Order on its way"
    assert invalid_page.status_code == 422


def test_inbox_unread_count_is_scoped_to_current_user(monkeypatch: Any) -> None:
    pool = InboxPool(unread_count=4)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get(f"{INBOX_URL}/unread-count")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"unread_count": 4}
    assert pool.count_args == (USER_ID,)


def test_mark_notification_read_marks_only_the_current_users_notification(
    monkeypatch: Any,
) -> None:
    pool = InboxPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            own_response = client.post(f"{INBOX_URL}/{NOTIFICATION_ID}/read")
            repeated_response = client.post(f"{INBOX_URL}/{NOTIFICATION_ID}/read")
            other_response = client.post(f"{INBOX_URL}/{OTHER_USERS_NOTIFICATION_ID}/read")
            missing_response = client.post(f"{INBOX_URL}/80000000-0000-0000-0000-000000000555/read")
    finally:
        app.dependency_overrides.clear()

    assert own_response.status_code == 204
    assert own_response.content == b""
    assert repeated_response.status_code == 204
    assert other_response.status_code == 404
    assert other_response.json() == {"detail": "Notification not found"}
    assert missing_response.status_code == 404
    assert pool.read_ids == [NOTIFICATION_ID, NOTIFICATION_ID]


def test_mark_all_notifications_read_updates_only_current_users_unread_rows(
    monkeypatch: Any,
) -> None:
    pool = InboxPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post(f"{INBOX_URL}/read-all")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 204
    assert pool.read_all_args == (USER_ID,)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", INBOX_URL),
        ("GET", f"{INBOX_URL}/unread-count"),
        ("POST", f"{INBOX_URL}/read-all"),
        ("POST", f"{INBOX_URL}/{NOTIFICATION_ID}/read"),
    ],
)
def test_inbox_requires_authentication(monkeypatch: Any, method: str, path: str) -> None:
    pool = InboxPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.request(method, path)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert pool.fetch_calls == []
    assert pool.read_all_args is None


def test_inbox_rejects_unsupported_locale(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, InboxPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/de-de/notifications/inbox/unread-count")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


# Order notification task


def sample_order(
    status: OrderStatus = OrderStatus.PENDING,
    language: LanguageCode = LanguageCode.HY_AM,
) -> OrderRead:
    return OrderRead.model_validate(
        {
            "id": ORDER_ID,
            "order_number": ORDER_NUMBER,
            "user_id": USER_ID,
            "status": status,
            "email_language": language,
            "payment_method": "cash_on_delivery",
            "payment_status": "unpaid",
            "subtotal": Decimal("25.98"),
            "delivery_fee": Decimal("2.00"),
            "total": Decimal("27.98"),
            "currency": "AMD",
            "customer_first_name": "Jane",
            "customer_last_name": "Doe",
            "customer_email": "jane@example.com",
            "contact_phone": "+37499123456",
            "requested_delivery_at": None,
            "created_at": NOW,
            "updated_at": NOW,
            "delivery_address": {
                "country": "Armenia",
                "region": "Yerevan",
                "city": "Yerevan",
                "street": "Northern Avenue",
                "building_number": "10/1",
                "entrance": None,
                "floor": None,
                "apartment": None,
                "formatted_address": None,
                "location": None,
                "location_source": "yandex",
            },
            "delivery_notes": None,
            "items": [],
        }
    )


def preferences_row(**changes: bool) -> dict[str, object]:
    return {
        "order_confirmations": True,
        "delivery_updates": True,
        "subscription_reminders": True,
        "weekly_newsletter": True,
        "promotional_offers": False,
        "new_menu_items": True,
        **changes,
    }


class TaskPool:
    def __init__(
        self,
        *,
        preferences: dict[str, object] | None = None,
        registrations: list[dict[str, object]] | None = None,
        already_recorded: bool = False,
    ) -> None:
        self.preferences = preferences or preferences_row()
        self.registrations = registrations or []
        self.already_recorded = already_recorded
        self.inserted: tuple[object, ...] | None = None
        self.removed: tuple[object, ...] | None = None
        self.preferences_read = False
        self.closed = False

    async def fetchval(self, query: str, *args: object) -> object:
        assert "INSERT INTO user_notifications" in query
        assert "ON CONFLICT (id) DO NOTHING" in query
        self.inserted = args
        return None if self.already_recorded else args[0]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        assert "FROM user_notification_preferences" in query
        assert args == (USER_ID,)
        self.preferences_read = True
        return self.preferences

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "FROM user_fcm_registrations" in query
        assert args == (USER_ID,)
        return self.registrations

    async def execute(self, query: str, *args: object) -> str:
        assert "DELETE FROM user_fcm_registrations" in query
        self.removed = args
        return "DELETE 1"

    async def close(self) -> None:
        self.closed = True


class FakePushService:
    def __init__(self, failures: dict[str, Exception] | None = None) -> None:
        self.failures = failures or {}
        self.messages: list[messaging.Message] = []
        self.closed = False

    async def send(self, message: messaging.Message, *, dry_run: bool = False) -> str:
        assert dry_run is False
        target = message.fid or message.token
        assert isinstance(target, str)
        if target in self.failures:
            raise self.failures[target]
        self.messages.append(message)
        return "projects/nutrifood/messages/1"

    def close(self) -> None:
        self.closed = True


def configure_task(
    monkeypatch: pytest.MonkeyPatch,
    pool: TaskPool,
    *,
    order: OrderRead,
    push_enabled: bool,
    push_service: FakePushService | None = None,
) -> list[Settings]:
    created_services: list[Settings] = []

    async def create_task_pool() -> TaskPool:
        return pool

    async def get_order(task_pool: object, order_id: UUID) -> OrderRead:
        assert task_pool is pool
        assert order_id == ORDER_ID
        return order

    def create_push_service(settings: Settings) -> FakePushService:
        created_services.append(settings)
        if push_service is None:
            raise AssertionError("Firebase must not be initialized")
        return push_service

    monkeypatch.setattr(tasks, "create_pool", create_task_pool)
    monkeypatch.setattr(tasks, "get_admin_order", get_order)
    monkeypatch.setattr(tasks, "create_firebase_service", create_push_service)
    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: Settings(_env_file=None, push_order_notifications_enabled=push_enabled),
    )
    return created_services


async def test_order_status_task_writes_localized_inbox_row_without_push_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = TaskPool(registrations=[{"registration_id": FIREBASE_FID, "registration_type": "fid"}])
    created_services = configure_task(
        monkeypatch,
        pool,
        order=sample_order(OrderStatus.OUT_FOR_DELIVERY),
        push_enabled=False,
    )

    recorded = await tasks._notify_order_event(
        NOTIFICATION_ID, ORDER_ID, OrderStatus.OUT_FOR_DELIVERY
    )

    assert recorded is True
    assert pool.inserted is not None
    notification_id, user_id, kind, title, body, data = pool.inserted
    assert (notification_id, user_id, kind) == (NOTIFICATION_ID, USER_ID, "order_status_changed")
    assert json.loads(str(title)) == {
        "HY-AM": "Պատվերը ճանապարհին է",
        "EN-US": "Order on its way",
        "RU-RU": "Заказ в пути",
    }
    assert json.loads(str(body)) == {
        "HY-AM": f"Ձեր #{ORDER_NUMBER} պատվերը ճանապարհին է։",
        "EN-US": f"Your order #{ORDER_NUMBER} is out for delivery.",
        "RU-RU": f"Ваш заказ №{ORDER_NUMBER} уже в пути.",
    }
    assert json.loads(str(data)) == {
        "order_id": str(ORDER_ID),
        "order_number": ORDER_NUMBER,
        "status": "out_for_delivery",
    }
    assert pool.preferences_read is False
    assert created_services == []
    assert pool.closed is True


async def test_order_placed_task_writes_order_placed_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = TaskPool()
    configure_task(monkeypatch, pool, order=sample_order(), push_enabled=False)

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID) is True

    assert pool.inserted is not None
    assert pool.inserted[2] == "order_placed"
    assert json.loads(str(pool.inserted[4]))["EN-US"] == (
        f"We've received your order #{ORDER_NUMBER}."
    )
    assert json.loads(str(pool.inserted[5]))["status"] == "pending"


@pytest.mark.parametrize(
    ("status", "preference"),
    [(None, "order_confirmations"), (OrderStatus.DELIVERED, "delivery_updates")],
)
async def test_order_push_is_skipped_when_the_user_preference_is_off(
    monkeypatch: pytest.MonkeyPatch,
    status: OrderStatus | None,
    preference: str,
) -> None:
    pool = TaskPool(
        preferences=preferences_row(**{preference: False}),
        registrations=[{"registration_id": FIREBASE_FID, "registration_type": "fid"}],
    )
    created_services = configure_task(
        monkeypatch,
        pool,
        order=sample_order(status or OrderStatus.PENDING),
        push_enabled=True,
    )

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID, status) is True

    assert pool.inserted is not None
    assert pool.preferences_read is True
    assert created_services == []


async def test_order_push_is_sent_to_every_registration_when_flag_and_preference_allow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unregistered_token = "stale-fcm-registration-token-at-least-twenty"
    pool = TaskPool(
        registrations=[
            {"registration_id": FIREBASE_FID, "registration_type": "fid"},
            {"registration_id": unregistered_token, "registration_type": "token"},
            {"registration_id": FCM_TOKEN, "registration_type": "token"},
        ]
    )
    push_service = FakePushService(
        failures={unregistered_token: messaging.UnregisteredError("Requested entity not found")}
    )
    created_services = configure_task(
        monkeypatch,
        pool,
        order=sample_order(OrderStatus.DELIVERED, LanguageCode.EN_US),
        push_enabled=True,
        push_service=push_service,
    )

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID, OrderStatus.DELIVERED)

    assert len(created_services) == 1
    assert push_service.closed is True
    assert [(message.fid, message.token) for message in push_service.messages] == [
        (FIREBASE_FID, None),
        (None, FCM_TOKEN),
    ]
    message = push_service.messages[0]
    assert message.notification.title == "Order delivered"
    assert message.notification.body == (
        f"Your order #{ORDER_NUMBER} has been delivered. Enjoy your meal!"
    )
    assert message.data == {
        "type": "order_status_changed",
        "notification_id": str(NOTIFICATION_ID),
        "order_id": str(ORDER_ID),
        "order_number": ORDER_NUMBER,
        "status": "delivered",
    }
    assert pool.removed is not None
    assert pool.removed[1:] == (unregistered_token, "token", USER_ID)


async def test_order_push_failure_does_not_fail_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = TaskPool(registrations=[{"registration_id": FIREBASE_FID, "registration_type": "fid"}])
    configure_task(monkeypatch, pool, order=sample_order(), push_enabled=True)

    def broken_firebase(settings: Settings) -> FakePushService:
        raise ValueError("Firebase credentials are missing")

    monkeypatch.setattr(tasks, "create_firebase_service", broken_firebase)

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID) is True
    assert pool.inserted is not None
    assert pool.closed is True


async def test_redelivered_order_task_does_not_duplicate_row_or_push(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = TaskPool(
        already_recorded=True,
        registrations=[{"registration_id": FIREBASE_FID, "registration_type": "fid"}],
    )
    created_services = configure_task(monkeypatch, pool, order=sample_order(), push_enabled=True)

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID) is False
    assert pool.preferences_read is False
    assert created_services == []


async def test_stale_status_is_recorded_without_push(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = TaskPool(registrations=[{"registration_id": FIREBASE_FID, "registration_type": "fid"}])
    created_services = configure_task(
        monkeypatch,
        pool,
        order=sample_order(OrderStatus.DELIVERED),
        push_enabled=True,
    )

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID, OrderStatus.PREPARING)
    assert pool.inserted is not None
    assert created_services == []


async def test_order_task_skips_missing_order(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = TaskPool()
    configure_task(monkeypatch, pool, order=sample_order(), push_enabled=True)

    async def missing_order(task_pool: object, order_id: UUID) -> OrderRead:
        raise OrderNotFoundError

    monkeypatch.setattr(tasks, "get_admin_order", missing_order)

    assert await tasks._notify_order_event(NOTIFICATION_ID, ORDER_ID) is False
    assert pool.inserted is None
    assert pool.closed is True


def test_every_order_status_has_copy_in_every_language() -> None:
    for status in OrderStatus:
        assert set(ORDER_STATUS_COPY[status]) == set(LanguageCode)


def test_notification_id_follows_the_celery_task_id() -> None:
    task_id = "8d2a9c1e-5f4b-4c3a-9e8d-7b6a5c4d3e2f"

    assert tasks.notification_id_for_task(task_id) == UUID(task_id)
    assert tasks.notification_id_for_task("custom-id") == tasks.notification_id_for_task(
        "custom-id"
    )
    assert tasks.notification_id_for_task(None) != tasks.notification_id_for_task(None)


@pytest.mark.parametrize(
    "task_name",
    [
        "backend.apps.notifications.tasks.notify_order_placed",
        "backend.apps.notifications.tasks.notify_order_status_changed",
    ],
)
def test_order_notification_tasks_are_registered_on_the_default_queue(task_name: str) -> None:
    task = celery_app.tasks[task_name]
    route = celery_app.amqp.router.route(task._get_exec_options(), task.name)

    assert route["queue"].name == "default"
    assert task.acks_late is True
    assert task.ignore_result is True
    assert task.max_retries == 3


# Producers


class BrokenTask:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def delay(self, *args: object) -> None:
        self.calls.append(args)
        raise ConnectionError("Broker is unavailable")


async def test_order_status_update_survives_notification_enqueue_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = sample_order(OrderStatus.OUT_FOR_DELIVERY)
    email_task = BrokenTask()
    notification_task = BrokenTask()

    async def update_order_status(
        pool: object, order_id: UUID, status: OrderStatus
    ) -> tuple[OrderRead, bool]:
        return order, True

    monkeypatch.setattr(orders_service.repository, "update_order_status", update_order_status)
    monkeypatch.setattr(orders_service, "send_order_status_email", email_task)
    monkeypatch.setattr(orders_service, "notify_order_status_changed", notification_task)

    result = await orders_service.update_admin_order_status(
        object(),  # type: ignore[arg-type]
        ORDER_ID,
        OrderStatus.OUT_FOR_DELIVERY,
    )

    assert result is order
    assert email_task.calls == [(str(ORDER_ID), "out_for_delivery")]
    assert notification_task.calls == [(str(ORDER_ID), "out_for_delivery")]


async def test_unchanged_order_status_does_not_enqueue_notification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = sample_order(OrderStatus.OUT_FOR_DELIVERY)
    notification_task = BrokenTask()

    async def update_order_status(
        pool: object, order_id: UUID, status: OrderStatus
    ) -> tuple[OrderRead, bool]:
        return order, False

    monkeypatch.setattr(orders_service.repository, "update_order_status", update_order_status)
    monkeypatch.setattr(orders_service, "notify_order_status_changed", notification_task)

    await orders_service.update_admin_order_status(
        object(),  # type: ignore[arg-type]
        ORDER_ID,
        OrderStatus.OUT_FOR_DELIVERY,
    )

    assert notification_task.calls == []


async def test_place_order_survives_notification_enqueue_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = sample_order()
    email_task = BrokenTask()
    notification_task = BrokenTask()

    class PlacedOrder:
        def __init__(self) -> None:
            self.order = order
            self.created = True

    async def place_order(*args: object) -> PlacedOrder:
        return PlacedOrder()

    monkeypatch.setattr(checkout_service.repository, "place_order", place_order)
    monkeypatch.setattr(checkout_service, "send_order_preparing_email", email_task)
    monkeypatch.setattr(checkout_service, "notify_order_placed", notification_task)

    result = await checkout_service.place_order(
        object(),  # type: ignore[arg-type]
        USER_ID,
        PlaceOrderRequest(
            address_id=UUID("90000000-0000-0000-0000-000000000001"),
            payment_method="cash_on_delivery",
            contact_phone="+37499123456",
        ),
        "idempotency-key",
        "AMD",
        LanguageCode.EN_US,
    )

    assert result is order
    assert email_task.calls == [(str(ORDER_ID), "EN-US")]
    assert notification_task.calls == [(str(ORDER_ID),)]
