import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import cast
from uuid import UUID

import asyncpg

from backend.apps.common.db import json_object, rows_affected
from backend.apps.notifications.inbox.schemas import (
    UserNotificationCreate,
    UserNotificationKind,
    UserNotificationRecord,
)

USER_NOTIFICATION_COLUMNS = """
    n.id,
    n.kind,
    n.title,
    n.body,
    n.data,
    n.read_at,
    n.created_at
"""


def _localized_strings(value: object) -> dict[str, str]:
    return {key: str(text) for key, text in json_object(value).items()}


def user_notification_from_record(record: Mapping[str, object]) -> UserNotificationRecord:
    return UserNotificationRecord(
        id=cast(UUID, record["id"]),
        kind=UserNotificationKind(cast(str, record["kind"])),
        title=_localized_strings(record["title"]),
        body=_localized_strings(record["body"]),
        data=json_object(record["data"]),
        read_at=cast(datetime | None, record["read_at"]),
        created_at=cast(datetime, record["created_at"]),
    )


async def insert_user_notification(
    pool: asyncpg.Pool,
    *,
    notification_id: UUID,
    user_id: UUID,
    notification: UserNotificationCreate,
) -> bool:
    """Store the notification once; a repeated id (task redelivery) is a no-op."""
    inserted_id = await pool.fetchval(
        """
        INSERT INTO user_notifications (id, user_id, kind, title, body, data)
        VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb)
        ON CONFLICT (id) DO NOTHING
        RETURNING id
        """,
        notification_id,
        user_id,
        notification.kind.value,
        json.dumps(notification.title),
        json.dumps(notification.body),
        json.dumps(notification.data),
    )
    return inserted_id is not None


async def list_user_notifications(
    pool: asyncpg.Pool,
    user_id: UUID,
    limit: int,
    cursor: tuple[datetime, UUID] | None,
) -> list[UserNotificationRecord]:
    params: list[object] = [user_id]
    cursor_condition = ""

    if cursor is not None:
        params.extend(cursor)
        cursor_condition = """
            AND (n.created_at, n.id) < ($2, $3)
        """

    params.append(limit + 1)
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {USER_NOTIFICATION_COLUMNS}
            FROM user_notifications AS n
            WHERE n.user_id = $1
            {cursor_condition}
            ORDER BY n.created_at DESC, n.id DESC
            LIMIT ${len(params)}
            """,
            *params,
        ),
    )
    return [user_notification_from_record(row) for row in rows]


async def count_unread_user_notifications(pool: asyncpg.Pool, user_id: UUID) -> int:
    unread_count = await pool.fetchval(
        """
        SELECT count(*)
        FROM user_notifications
        WHERE user_id = $1 AND read_at IS NULL
        """,
        user_id,
    )
    return int(cast(int, unread_count))


async def mark_user_notification_read(
    pool: asyncpg.Pool,
    user_id: UUID,
    notification_id: UUID,
) -> bool:
    """Mark one of the user's notifications read; False when the user has no such row."""
    notification_exists = await pool.fetchval(
        """
        WITH matching_notification AS (
            SELECT id
            FROM user_notifications
            WHERE id = $1 AND user_id = $2
        ), updated_notification AS (
            UPDATE user_notifications
            SET read_at = now()
            WHERE id = $1 AND user_id = $2 AND read_at IS NULL
            RETURNING id
        )
        SELECT EXISTS (SELECT 1 FROM matching_notification)
        """,
        notification_id,
        user_id,
    )
    return notification_exists is True


async def mark_all_user_notifications_read(pool: asyncpg.Pool, user_id: UUID) -> int:
    command_status = cast(
        str,
        await pool.execute(
            """
            UPDATE user_notifications
            SET read_at = now()
            WHERE user_id = $1 AND read_at IS NULL
            """,
            user_id,
        ),
    )
    return rows_affected(command_status)
