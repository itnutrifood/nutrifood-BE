import asyncio
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import asyncpg
import sentry_sdk
from celery import Task
from celery.utils.log import get_task_logger

from backend.apps.common.enums import OrderStatus
from backend.apps.notifications.inbox.messages import (
    order_placed_notification,
    order_status_notification,
)
from backend.apps.notifications.inbox.schemas import UserNotificationCreate, UserNotificationKind
from backend.apps.notifications.inbox.service import create_user_notification
from backend.apps.notifications.schemas import NotificationPreferencesRead
from backend.apps.notifications.service import (
    get_notification_preferences,
    list_push_registrations,
    send_push_notification,
)
from backend.apps.notifications.service import prune_stale_fcm_registrations as prune_service
from backend.apps.orders.exceptions import OrderNotFoundError
from backend.apps.orders.repository import get_admin_order
from backend.apps.orders.schemas import OrderRead
from backend.config.celery_app import app
from backend.config.database import create_pool
from backend.config.firebase import create_firebase_service
from backend.config.settings import Settings, get_settings

logger = get_task_logger(__name__)

# Order events are user-facing, so keep them off the periodic queue this module routes to.
ORDER_NOTIFICATION_QUEUE = "default"


async def _prune_stale_fcm_registrations() -> int:
    settings = get_settings()
    pool = await create_pool()
    try:
        return await prune_service(
            pool,
            stale_days=settings.fcm_registration_stale_days,
        )
    finally:
        await pool.close()


@app.task(  # type: ignore[untyped-decorator]
    name="backend.apps.notifications.tasks.prune_stale_fcm_registrations",
    autoretry_for=(asyncpg.PostgresError,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
)
def prune_stale_fcm_registrations() -> int:
    removed_count = asyncio.run(_prune_stale_fcm_registrations())
    logger.info("Pruned %d stale FCM registrations", removed_count)
    return removed_count


def notification_id_for_task(task_id: str | None) -> UUID:
    """Use the Celery task id, which retries and redeliveries keep, as the inbox row id."""
    if not task_id:
        return uuid4()
    try:
        return UUID(task_id)
    except ValueError:
        return uuid5(NAMESPACE_URL, f"celery-task:{task_id}")


def _push_allowed(
    preferences: NotificationPreferencesRead,
    kind: UserNotificationKind,
) -> bool:
    if kind is UserNotificationKind.ORDER_PLACED:
        return preferences.order_confirmations
    return preferences.delivery_updates


async def _push_order_notification(
    pool: asyncpg.Pool,
    settings: Settings,
    notification_id: UUID,
    order: OrderRead,
    notification: UserNotificationCreate,
) -> int:
    """Best-effort push for a stored inbox entry; failures are logged, never raised."""
    if not settings.push_order_notifications_enabled:
        return 0

    try:
        preferences = await get_notification_preferences(pool, order.user_id)
        if not _push_allowed(preferences, notification.kind):
            logger.info(
                "Skipped %s push because the user turned it off notification_id=%s",
                notification.kind.value,
                notification_id,
            )
            return 0

        registrations = await list_push_registrations(pool, order.user_id)
        if not registrations:
            return 0

        language = order.email_language.value
        firebase_service = create_firebase_service(settings)
        try:
            sent_count = await send_push_notification(
                pool,
                firebase_service,
                order.user_id,
                registrations,
                title=notification.title[language],
                body=notification.body[language],
                data={
                    "type": notification.kind.value,
                    "notification_id": str(notification_id),
                    **notification.data,
                },
            )
        finally:
            firebase_service.close()
        logger.info(
            "Sent %d of %d %s pushes notification_id=%s",
            sent_count,
            len(registrations),
            notification.kind.value,
            notification_id,
        )
        return sent_count
    except Exception:
        sentry_sdk.capture_exception()
        logger.exception(
            "Could not send %s push notification_id=%s",
            notification.kind.value,
            notification_id,
        )
        return 0


async def _notify_order_event(
    notification_id: UUID,
    order_id: UUID,
    status: OrderStatus | None = None,
) -> bool:
    """Write the inbox entry for an order event, then push it when allowed.

    ``status`` is None for a newly placed order and the new status for a status change.
    """
    settings = get_settings()
    pool = await create_pool()
    try:
        try:
            order = await get_admin_order(pool, order_id)
        except OrderNotFoundError:
            logger.warning("Skipped order notification for a missing order order_id=%s", order_id)
            return False

        notification = (
            order_placed_notification(order.id, order.order_number, order.status)
            if status is None
            else order_status_notification(order.id, order.order_number, status)
        )
        created = await create_user_notification(
            pool,
            notification_id=notification_id,
            user_id=order.user_id,
            notification=notification,
        )
        if not created:
            # Already handled by an earlier delivery of this task: do not push twice.
            logger.info(
                "Skipped duplicate %s notification notification_id=%s",
                notification.kind.value,
                notification_id,
            )
            return False

        if status is not None and order.status != status:
            logger.info(
                "Skipped push for stale order status order_id=%s status=%s",
                order_id,
                status,
            )
            return True

        await _push_order_notification(pool, settings, notification_id, order, notification)
        return True
    finally:
        await pool.close()


@app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="backend.apps.notifications.tasks.notify_order_placed",
    queue=ORDER_NOTIFICATION_QUEUE,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
)
def notify_order_placed(self: Task, order_id: str) -> bool:
    return asyncio.run(
        _notify_order_event(notification_id_for_task(self.request.id), UUID(order_id))
    )


@app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="backend.apps.notifications.tasks.notify_order_status_changed",
    queue=ORDER_NOTIFICATION_QUEUE,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
    acks_late=True,
    ignore_result=True,
)
def notify_order_status_changed(self: Task, order_id: str, status: str) -> bool:
    return asyncio.run(
        _notify_order_event(
            notification_id_for_task(self.request.id),
            UUID(order_id),
            OrderStatus(status),
        )
    )
