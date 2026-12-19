from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg

from backend.apps.common.enums import LanguageCode
from backend.apps.common.exceptions import InvalidCursorError
from backend.apps.common.localization import localized_text
from backend.apps.common.pagination import CursorPage, decode_cursor, encode_cursor
from backend.apps.notifications.inbox import repository
from backend.apps.notifications.inbox.exceptions import UserNotificationNotFoundError
from backend.apps.notifications.inbox.schemas import (
    UnreadNotificationCountRead,
    UserNotificationCreate,
    UserNotificationRead,
    UserNotificationRecord,
)


@dataclass(frozen=True)
class UserNotificationCursor:
    created_at: datetime
    notification_id: UUID


def _parse_notification_cursor(cursor: str) -> UserNotificationCursor:
    payload = decode_cursor(cursor)
    created_at = payload.get("created_at")
    notification_id = payload.get("notification_id")

    if not isinstance(created_at, str) or not created_at:
        raise InvalidCursorError("Invalid notification cursor")
    if not isinstance(notification_id, str):
        raise InvalidCursorError("Invalid notification cursor")

    try:
        parsed_created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        parsed_notification_id = UUID(notification_id)
    except ValueError as exc:
        raise InvalidCursorError("Invalid notification cursor") from exc

    if parsed_created_at.tzinfo is None:
        raise InvalidCursorError("Invalid notification cursor")

    return UserNotificationCursor(
        created_at=parsed_created_at,
        notification_id=parsed_notification_id,
    )


def _notification_cursor(notification: UserNotificationRecord) -> str:
    return encode_cursor(
        {"created_at": notification.created_at, "notification_id": notification.id}
    )


def _text_in_language(values: dict[str, str], language: LanguageCode) -> str:
    return (
        localized_text(values, language)
        or values.get(LanguageCode.EN_US.value)
        or next(iter(values.values()), "")
    )


def to_user_notification_read(
    notification: UserNotificationRecord,
    language: LanguageCode,
) -> UserNotificationRead:
    return UserNotificationRead(
        id=notification.id,
        kind=notification.kind,
        title=_text_in_language(notification.title, language),
        body=_text_in_language(notification.body, language),
        data=notification.data,
        is_read=notification.read_at is not None,
        read_at=notification.read_at,
        created_at=notification.created_at,
    )


async def list_user_notifications(
    pool: asyncpg.Pool,
    user_id: UUID,
    language: LanguageCode,
    limit: int,
    cursor: str | None,
) -> CursorPage[UserNotificationRead]:
    parsed_cursor = _parse_notification_cursor(cursor) if cursor is not None else None
    notifications = await repository.list_user_notifications(
        pool,
        user_id,
        limit,
        (
            (parsed_cursor.created_at, parsed_cursor.notification_id)
            if parsed_cursor is not None
            else None
        ),
    )
    next_cursor = (
        _notification_cursor(notifications[limit - 1]) if len(notifications) > limit else None
    )
    return CursorPage(
        items=[
            to_user_notification_read(notification, language)
            for notification in notifications[:limit]
        ],
        limit=limit,
        next_cursor=next_cursor,
    )


async def get_unread_notification_count(
    pool: asyncpg.Pool,
    user_id: UUID,
) -> UnreadNotificationCountRead:
    unread_count = await repository.count_unread_user_notifications(pool, user_id)
    return UnreadNotificationCountRead(unread_count=unread_count)


async def mark_user_notification_read(
    pool: asyncpg.Pool,
    user_id: UUID,
    notification_id: UUID,
) -> None:
    if not await repository.mark_user_notification_read(pool, user_id, notification_id):
        raise UserNotificationNotFoundError


async def mark_all_user_notifications_read(pool: asyncpg.Pool, user_id: UUID) -> int:
    return await repository.mark_all_user_notifications_read(pool, user_id)


async def create_user_notification(
    pool: asyncpg.Pool,
    *,
    notification_id: UUID,
    user_id: UUID,
    notification: UserNotificationCreate,
) -> bool:
    return await repository.insert_user_notification(
        pool,
        notification_id=notification_id,
        user_id=user_id,
        notification=notification,
    )
