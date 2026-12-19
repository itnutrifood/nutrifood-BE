from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi import status as http_status

from backend.apps.accounts.avatar_service import (
    complete_avatar_upload,
    create_avatar_upload,
    delete_avatar,
)
from backend.apps.accounts.dependencies import RequireAuth
from backend.apps.accounts.schemas import UserRead
from backend.apps.assets.dependencies import AssetStorage
from backend.apps.assets.schemas import AssetUploadCreated, AssetUploadDescriptor
from backend.config.database import DbPool
from backend.config.settings import Settings, get_settings

router = APIRouter(tags=["accounts:avatar"])


@router.post(
    "/uploads",
    response_model=AssetUploadCreated,
    status_code=http_status.HTTP_201_CREATED,
)
async def create_current_user_avatar_upload(
    payload: AssetUploadDescriptor,
    current_user: RequireAuth,
    storage: AssetStorage,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AssetUploadCreated:
    """Return a presigned URL for uploading a new avatar image directly to storage."""
    return await create_avatar_upload(
        storage,
        current_user.id,
        payload,
        settings.r2_upload_url_expire_seconds,
    )


@router.post("/uploads/{upload_id}/complete", response_model=UserRead)
async def complete_current_user_avatar_upload(
    upload_id: UUID,
    payload: AssetUploadDescriptor,
    current_user: RequireAuth,
    pool: DbPool,
    storage: AssetStorage,
) -> UserRead:
    """Validate the uploaded image and make it the current user's avatar."""
    return await complete_avatar_upload(pool, storage, current_user.id, upload_id, payload)


@router.delete("", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_current_user_avatar(
    current_user: RequireAuth,
    pool: DbPool,
    storage: AssetStorage,
) -> Response:
    """Remove the current user's avatar and delete its stored image."""
    await delete_avatar(pool, storage, current_user.id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
