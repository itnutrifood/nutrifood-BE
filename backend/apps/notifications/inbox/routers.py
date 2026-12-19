from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi import status as http_status

from backend.apps.accounts.dependencies import RequireAuth
from backend.apps.common.localization import LocaleFromPath, get_locale_from_path
from backend.apps.common.pagination import CursorPage
from backend.apps.notifications.inbox.schemas import (
    UnreadNotificationCountRead,
    UserNotificationRead,
)
from backend.apps.notifications.inbox.service import (
    get_unread_notification_count,
    list_user_notifications,
    mark_all_user_notifications_read,
    mark_user_notification_read,
)
from backend.config.database import DbPool

router = APIRouter(
    prefix="/notifications/inbox",
    tags=["notifications"],
    dependencies=[Depends(get_locale_from_path)],
)


@router.get("", response_model=CursorPage[UserNotificationRead])
async def list_current_user_notifications(
    language: LocaleFromPath,
    current_user: RequireAuth,
    pool: DbPool,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(min_length=1)] = None,
) -> CursorPage[UserNotificationRead]:
    return await list_user_notifications(pool, current_user.id, language, limit, cursor)


@router.get("/unread-count", response_model=UnreadNotificationCountRead)
async def read_current_user_unread_notification_count(
    current_user: RequireAuth,
    pool: DbPool,
) -> UnreadNotificationCountRead:
    return await get_unread_notification_count(pool, current_user.id)


@router.post("/read-all", status_code=http_status.HTTP_204_NO_CONTENT)
async def mark_all_current_user_notifications_read(
    current_user: RequireAuth,
    pool: DbPool,
) -> Response:
    await mark_all_user_notifications_read(pool, current_user.id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)


@router.post("/{notification_id}/read", status_code=http_status.HTTP_204_NO_CONTENT)
async def mark_current_user_notification_read(
    notification_id: UUID,
    current_user: RequireAuth,
    pool: DbPool,
) -> Response:
    await mark_user_notification_read(pool, current_user.id, notification_id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
