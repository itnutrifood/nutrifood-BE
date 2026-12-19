from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class UserNotificationKind(StrEnum):
    ORDER_PLACED = "order_placed"
    ORDER_STATUS_CHANGED = "order_status_changed"


class UserNotificationCreate(BaseModel):
    """A new inbox entry with its text in every supported language."""

    kind: UserNotificationKind
    title: dict[str, str]
    body: dict[str, str]
    data: dict[str, str]


class UserNotificationRecord(BaseModel):
    """A stored inbox entry with its text in every supported language."""

    id: UUID
    kind: UserNotificationKind
    title: dict[str, str]
    body: dict[str, str]
    data: dict[str, Any]
    read_at: datetime | None
    created_at: datetime


class UserNotificationRead(BaseModel):
    id: UUID
    kind: UserNotificationKind
    title: str
    body: str
    data: dict[str, Any]
    is_read: bool
    read_at: datetime | None
    created_at: datetime


class UnreadNotificationCountRead(BaseModel):
    unread_count: int
