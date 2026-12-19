import logging
from uuid import UUID

import asyncpg

from backend.apps.accounts import repository
from backend.apps.accounts.schemas import UserRead
from backend.apps.accounts.service import user_read_from_record
from backend.apps.assets.exceptions import AssetStorageUnavailableError
from backend.apps.assets.schemas import AssetPurpose, AssetUploadCreated, AssetUploadDescriptor
from backend.apps.assets.service import (
    complete_owned_asset_upload,
    create_owned_asset_upload,
    delete_asset_urls,
)
from backend.apps.assets.storage import AssetObjectStorage

logger = logging.getLogger(__name__)


async def create_avatar_upload(
    storage: AssetObjectStorage,
    user_id: UUID,
    payload: AssetUploadDescriptor,
    expires_in: int,
) -> AssetUploadCreated:
    return await create_owned_asset_upload(
        storage,
        AssetPurpose.USER_AVATAR,
        user_id,
        payload,
        expires_in,
    )


async def complete_avatar_upload(
    pool: asyncpg.Pool,
    storage: AssetObjectStorage,
    user_id: UUID,
    upload_id: UUID,
    payload: AssetUploadDescriptor,
) -> UserRead:
    asset = await complete_owned_asset_upload(
        storage,
        AssetPurpose.USER_AVATAR,
        user_id,
        upload_id,
        payload,
    )
    user, previous_avatar_url = await repository.set_user_avatar_url(pool, user_id, asset.url)
    # A retried completion replaces the avatar with itself; that object must be kept.
    if previous_avatar_url is not None and previous_avatar_url != asset.url:
        await _delete_avatar_object(storage, user_id, previous_avatar_url)
    return user_read_from_record(user)


async def delete_avatar(
    pool: asyncpg.Pool,
    storage: AssetObjectStorage,
    user_id: UUID,
) -> None:
    previous_avatar_url = await repository.clear_user_avatar_url(pool, user_id)
    if previous_avatar_url is not None:
        await _delete_avatar_object(storage, user_id, previous_avatar_url)


async def _delete_avatar_object(
    storage: AssetObjectStorage,
    user_id: UUID,
    avatar_url: str,
) -> None:
    try:
        await delete_asset_urls(
            storage,
            AssetPurpose.USER_AVATAR,
            [avatar_url],
            owner_id=user_id,
        )
    except AssetStorageUnavailableError:
        # The user row no longer references the object, so a failed delete only leaves an
        # orphan in storage; it must not fail the request that already changed the avatar.
        logger.warning(
            "Could not delete replaced avatar object user_id=%s avatar_url=%s",
            user_id,
            avatar_url,
            exc_info=True,
        )
