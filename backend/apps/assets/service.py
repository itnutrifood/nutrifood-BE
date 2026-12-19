import asyncio
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from io import BytesIO
from uuid import UUID, uuid4

from PIL import Image, UnidentifiedImageError

from backend.apps.assets.exceptions import (
    AssetStorageUnavailableError,
    AssetUploadNotFoundError,
    InvalidAssetUploadError,
)
from backend.apps.assets.schemas import (
    AssetPurpose,
    AssetRead,
    AssetUploadCompletion,
    AssetUploadCreated,
    AssetUploadDescriptor,
    AssetUploadRequest,
    ImageAssetMetadata,
)
from backend.apps.assets.storage import AssetObjectStorage, ObjectMetadata
from backend.apps.products.schemas import (
    MAX_PRODUCT_IMAGE_DIMENSION,
    MAX_PRODUCT_IMAGE_SIZE_BYTES,
)


class AssetValidator(StrEnum):
    IMAGE = "image"


@dataclass(frozen=True)
class AssetUploadPolicy:
    """Server-owned rules for one asset purpose.

    Owner-scoped policies put ``{owner_id}`` in both prefixes. The owner is always the
    authenticated principal, so an upload can only be completed by the owner that created it.
    """

    pending_prefix: str
    public_prefix: str
    content_type_extensions: Mapping[str, str]
    max_size_bytes: int
    validator: AssetValidator
    max_image_dimension: int | None = None
    owner_scoped: bool = False


@dataclass(frozen=True)
class _AssetDescriptor:
    purpose: AssetPurpose
    content_type: str
    size_bytes: int


IMAGE_CONTENT_TYPE_EXTENSIONS: Mapping[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
MAX_SUBSCRIPTION_PLAN_IMAGE_DIMENSION = 4096
MAX_SUBSCRIPTION_PLAN_IMAGE_SIZE_BYTES = 5 * 1024 * 1024
MAX_USER_AVATAR_DIMENSION = 4096
MAX_USER_AVATAR_SIZE_BYTES = 5 * 1024 * 1024

ASSET_UPLOAD_POLICIES: dict[AssetPurpose, AssetUploadPolicy] = {
    AssetPurpose.PRODUCT_IMAGE: AssetUploadPolicy(
        pending_prefix="pending/products/images",
        public_prefix="products/images",
        content_type_extensions=IMAGE_CONTENT_TYPE_EXTENSIONS,
        max_size_bytes=MAX_PRODUCT_IMAGE_SIZE_BYTES,
        validator=AssetValidator.IMAGE,
        max_image_dimension=MAX_PRODUCT_IMAGE_DIMENSION,
    ),
    AssetPurpose.SUBSCRIPTION_PLAN_IMAGE: AssetUploadPolicy(
        pending_prefix="pending/subscription-plans/images",
        public_prefix="subscription-plans/images",
        content_type_extensions=IMAGE_CONTENT_TYPE_EXTENSIONS,
        max_size_bytes=MAX_SUBSCRIPTION_PLAN_IMAGE_SIZE_BYTES,
        validator=AssetValidator.IMAGE,
        max_image_dimension=MAX_SUBSCRIPTION_PLAN_IMAGE_DIMENSION,
    ),
    AssetPurpose.USER_AVATAR: AssetUploadPolicy(
        pending_prefix="pending/users/{owner_id}/avatars",
        public_prefix="users/{owner_id}/avatars",
        content_type_extensions=IMAGE_CONTENT_TYPE_EXTENSIONS,
        max_size_bytes=MAX_USER_AVATAR_SIZE_BYTES,
        validator=AssetValidator.IMAGE,
        max_image_dimension=MAX_USER_AVATAR_DIMENSION,
        owner_scoped=True,
    ),
}
PILLOW_FORMAT_MEDIA_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


def _policy_for(purpose: AssetPurpose) -> AssetUploadPolicy:
    return ASSET_UPLOAD_POLICIES[purpose]


def _validate_descriptor(
    policy: AssetUploadPolicy,
    content_type: str,
    size_bytes: int,
) -> None:
    if content_type not in policy.content_type_extensions:
        raise InvalidAssetUploadError("Content type is not allowed for this asset purpose")
    if size_bytes > policy.max_size_bytes:
        raise InvalidAssetUploadError(
            f"Asset exceeds the {policy.max_size_bytes // (1024 * 1024)} MiB limit"
        )


def _resolve_prefix(policy: AssetUploadPolicy, prefix: str, owner_id: UUID | None) -> str:
    if not policy.owner_scoped:
        if owner_id is not None:
            raise RuntimeError("Asset purpose is not owner-scoped")
        return prefix
    if owner_id is None:
        raise RuntimeError("Owner-scoped asset purposes require an owner")
    return prefix.format(owner_id=owner_id)


def _staging_key(policy: AssetUploadPolicy, upload_id: UUID, owner_id: UUID | None) -> str:
    return f"{_resolve_prefix(policy, policy.pending_prefix, owner_id)}/{upload_id}"


def _final_key(
    policy: AssetUploadPolicy,
    upload_id: UUID,
    content_type: str,
    owner_id: UUID | None,
) -> str:
    extension = policy.content_type_extensions[content_type]
    public_prefix = _resolve_prefix(policy, policy.public_prefix, owner_id)
    return f"{public_prefix}/{upload_id}.{extension}"


def _admin_descriptor(payload: AssetUploadRequest | AssetUploadCompletion) -> _AssetDescriptor:
    return _AssetDescriptor(
        purpose=AssetPurpose(payload.purpose),
        content_type=payload.content_type,
        size_bytes=payload.size_bytes,
    )


def _owned_descriptor(
    purpose: AssetPurpose,
    payload: AssetUploadDescriptor,
) -> _AssetDescriptor:
    return _AssetDescriptor(
        purpose=purpose,
        content_type=payload.content_type,
        size_bytes=payload.size_bytes,
    )


async def _create_upload(
    storage: AssetObjectStorage,
    descriptor: _AssetDescriptor,
    expires_in: int,
    owner_id: UUID | None,
) -> AssetUploadCreated:
    policy = _policy_for(descriptor.purpose)
    _validate_descriptor(policy, descriptor.content_type, descriptor.size_bytes)
    upload_id = uuid4()
    upload_url = storage.create_upload_url(
        _staging_key(policy, upload_id, owner_id),
        descriptor.content_type,
        expires_in,
    )
    return AssetUploadCreated(
        upload_id=upload_id,
        purpose=descriptor.purpose,
        upload_url=upload_url,
        headers={"Content-Type": descriptor.content_type},
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
    )


async def create_asset_upload(
    storage: AssetObjectStorage,
    payload: AssetUploadRequest,
    expires_in: int,
) -> AssetUploadCreated:
    return await _create_upload(storage, _admin_descriptor(payload), expires_in, None)


async def create_owned_asset_upload(
    storage: AssetObjectStorage,
    purpose: AssetPurpose,
    owner_id: UUID,
    payload: AssetUploadDescriptor,
    expires_in: int,
) -> AssetUploadCreated:
    """Create an upload whose object keys are namespaced by the authenticated owner."""
    return await _create_upload(
        storage,
        _owned_descriptor(purpose, payload),
        expires_in,
        owner_id,
    )


def _validate_object_metadata(
    policy: AssetUploadPolicy,
    metadata: ObjectMetadata,
    payload: _AssetDescriptor,
) -> None:
    if metadata.content_type != payload.content_type:
        raise InvalidAssetUploadError("Uploaded asset content type does not match the request")
    if metadata.size_bytes != payload.size_bytes:
        raise InvalidAssetUploadError("Uploaded asset size does not match the request")
    if metadata.size_bytes > policy.max_size_bytes:
        raise InvalidAssetUploadError(
            f"Uploaded asset exceeds the {policy.max_size_bytes // (1024 * 1024)} MiB limit"
        )


def _validate_image_bytes(
    data: bytes,
    expected_content_type: str,
    max_dimension: int,
) -> ImageAssetMetadata:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                width, height = image.size
                detected_content_type = PILLOW_FORMAT_MEDIA_TYPES.get(image.format or "")
                if detected_content_type != expected_content_type:
                    raise InvalidAssetUploadError(
                        "Uploaded file contents do not match its content type"
                    )
                if width > max_dimension or height > max_dimension:
                    raise InvalidAssetUploadError(
                        f"Asset image dimensions cannot exceed {max_dimension}px"
                    )
                image.verify()
    except InvalidAssetUploadError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InvalidAssetUploadError("Asset image dimensions are too large") from exc
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        raise InvalidAssetUploadError("Uploaded file is not a valid image") from exc

    return ImageAssetMetadata(width=width, height=height)


def _validate_image_asset(
    data: bytes,
    expected_content_type: str,
    policy: AssetUploadPolicy,
) -> ImageAssetMetadata:
    if policy.max_image_dimension is None:
        raise RuntimeError("Image asset policies must define max_image_dimension")
    return _validate_image_bytes(data, expected_content_type, policy.max_image_dimension)


ASSET_VALIDATORS: dict[
    AssetValidator,
    Callable[[bytes, str, AssetUploadPolicy], ImageAssetMetadata],
] = {
    AssetValidator.IMAGE: _validate_image_asset,
}


async def _delete_invalid_upload(storage: AssetObjectStorage, object_key: str) -> None:
    try:
        await storage.delete_object(object_key)
    except AssetStorageUnavailableError:
        # A bucket lifecycle rule removes abandoned pending uploads as a backstop.
        pass


async def delete_asset_urls(
    storage: AssetObjectStorage,
    purpose: AssetPurpose,
    urls: Iterable[str],
    *,
    owner_id: UUID | None = None,
) -> None:
    """Delete objects this purpose's policy manages; foreign or unknown URLs are ignored.

    Owner-scoped purposes require ``owner_id`` and only delete that owner's objects.
    """
    # TODO: Enqueue deletions for durable Celery retries once worker infrastructure exists.
    policy = _policy_for(purpose)
    public_prefix = f"{_resolve_prefix(policy, policy.public_prefix, owner_id)}/"
    allowed_extensions = frozenset(policy.content_type_extensions.values())
    object_keys = {
        object_key
        for url in urls
        if (object_key := storage.object_key_from_public_url(url)) is not None
        and object_key.startswith(public_prefix)
        and _is_managed_asset_key(object_key, public_prefix, allowed_extensions)
    }
    await asyncio.gather(*(storage.delete_object(object_key) for object_key in object_keys))


async def delete_product_image_urls(
    storage: AssetObjectStorage,
    urls: Iterable[str],
) -> None:
    await delete_asset_urls(storage, AssetPurpose.PRODUCT_IMAGE, urls)


def _is_managed_asset_key(
    object_key: str,
    public_prefix: str,
    allowed_extensions: frozenset[str],
) -> bool:
    filename = object_key.removeprefix(public_prefix)
    asset_id, separator, extension = filename.rpartition(".")
    if not separator or "/" in filename or extension not in allowed_extensions:
        return False
    try:
        return str(UUID(asset_id)) == asset_id
    except ValueError:
        return False


async def _read_and_validate_asset(
    storage: AssetObjectStorage,
    object_key: str,
    policy: AssetUploadPolicy,
    payload: _AssetDescriptor,
) -> tuple[ObjectMetadata, ImageAssetMetadata]:
    metadata = await storage.head_object(object_key)
    _validate_object_metadata(policy, metadata, payload)
    data = await storage.read_object(object_key, metadata.etag, policy.max_size_bytes)
    if len(data) != metadata.size_bytes:
        raise InvalidAssetUploadError("Uploaded asset could not be read completely")

    validator = ASSET_VALIDATORS.get(policy.validator)
    if validator is None:
        raise RuntimeError(f"No asset validator is registered for {payload.purpose}")

    asset_metadata = await asyncio.to_thread(validator, data, payload.content_type, policy)
    return metadata, asset_metadata


def _asset_read(
    storage: AssetObjectStorage,
    upload_id: UUID,
    object_key: str,
    payload: _AssetDescriptor,
    metadata: ObjectMetadata,
    asset_metadata: ImageAssetMetadata,
) -> AssetRead:
    return AssetRead(
        id=upload_id,
        purpose=payload.purpose,
        object_key=object_key,
        url=storage.public_url(object_key),
        content_type=payload.content_type,
        size_bytes=metadata.size_bytes,
        metadata=asset_metadata,
    )


async def _completed_asset(
    storage: AssetObjectStorage,
    upload_id: UUID,
    policy: AssetUploadPolicy,
    payload: _AssetDescriptor,
    owner_id: UUID | None,
) -> AssetRead:
    final_key = _final_key(policy, upload_id, payload.content_type, owner_id)
    metadata, asset_metadata = await _read_and_validate_asset(
        storage,
        final_key,
        policy,
        payload,
    )
    return _asset_read(
        storage,
        upload_id,
        final_key,
        payload,
        metadata,
        asset_metadata,
    )


async def _complete_upload(
    storage: AssetObjectStorage,
    upload_id: UUID,
    payload: _AssetDescriptor,
    owner_id: UUID | None,
) -> AssetRead:
    policy = _policy_for(payload.purpose)
    _validate_descriptor(policy, payload.content_type, payload.size_bytes)
    staging_key = _staging_key(policy, upload_id, owner_id)
    final_key = _final_key(policy, upload_id, payload.content_type, owner_id)

    try:
        metadata, asset_metadata = await _read_and_validate_asset(
            storage,
            staging_key,
            policy,
            payload,
        )
    except AssetUploadNotFoundError:
        # Completing is idempotent when promotion succeeded but the client lost the response.
        return await _completed_asset(storage, upload_id, policy, payload, owner_id)
    except InvalidAssetUploadError:
        await _delete_invalid_upload(storage, staging_key)
        raise

    await storage.promote_object(staging_key, final_key, payload.content_type)
    return _asset_read(
        storage,
        upload_id,
        final_key,
        payload,
        metadata,
        asset_metadata,
    )


async def complete_asset_upload(
    storage: AssetObjectStorage,
    upload_id: UUID,
    payload: AssetUploadCompletion,
) -> AssetRead:
    return await _complete_upload(storage, upload_id, _admin_descriptor(payload), None)


async def complete_owned_asset_upload(
    storage: AssetObjectStorage,
    purpose: AssetPurpose,
    owner_id: UUID,
    upload_id: UUID,
    payload: AssetUploadDescriptor,
) -> AssetRead:
    """Validate and promote an upload from the owner's pending namespace.

    The object keys are derived from ``owner_id``, so an upload ID created by another owner
    resolves to a key that does not exist and completion fails as not found.
    """
    return await _complete_upload(
        storage,
        upload_id,
        _owned_descriptor(purpose, payload),
        owner_id,
    )
