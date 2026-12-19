import asyncio
from datetime import UTC, datetime
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from backend.apps.admin import auth as admin_auth_module
from backend.apps.assets import storage as storage_module
from backend.apps.assets.dependencies import get_asset_storage
from backend.apps.assets.exceptions import AssetUploadNotFoundError
from backend.apps.assets.schemas import AssetPurpose
from backend.apps.assets.storage import ObjectMetadata, R2ObjectStorage
from backend.config.database import get_pool
from fastapi.testclient import TestClient
from PIL import Image

ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
UPLOAD_ID = UUID("50000000-0000-0000-0000-000000000001")


def test_r2_storage_extracts_only_canonical_public_object_keys(monkeypatch: Any) -> None:
    monkeypatch.setattr(storage_module.boto3, "client", lambda **_kwargs: object())
    storage = R2ObjectStorage(
        endpoint_url="https://account.r2.cloudflarestorage.com",
        access_key_id="access-key",
        secret_access_key="secret-key",
        bucket_name="assets",
        public_base_url="https://assets.example.test/cdn",
    )

    valid_url = "https://assets.example.test/cdn/products/images/image-id.jpg"
    assert storage.object_key_from_public_url(valid_url) == "products/images/image-id.jpg"
    assert storage.object_key_from_public_url(f"{valid_url}?version=1") is None
    assert (
        storage.object_key_from_public_url(
            "https://assets.example.test/cdn/products/%2E%2E/private.jpg"
        )
        is None
    )
    assert (
        storage.object_key_from_public_url(
            "https://assets.example.test/cdn-other/products/images/image-id.jpg"
        )
        is None
    )
    assert (
        storage.object_key_from_public_url(
            "https://assets.example.test.evil/cdn/products/images/image-id.jpg"
        )
        is None
    )


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def png_bytes(width: int = 32, height: int = 24) -> bytes:
    output = BytesIO()
    Image.new("RGB", (width, height), color=(40, 120, 80)).save(output, format="PNG")
    return output.getvalue()


class FakeAssetStorage:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.created_upload: tuple[str, str, int] | None = None
        self.promoted: tuple[str, str, str] | None = None
        self.deleted: list[str] = []
        self.staging_exists = True
        self.final_exists = False

    def create_upload_url(self, object_key: str, content_type: str, expires_in: int) -> str:
        self.created_upload = (object_key, content_type, expires_in)
        return "https://r2.example.test/presigned-put"

    def public_url(self, object_key: str) -> str:
        return f"https://assets.example.test/{object_key}"

    def object_key_from_public_url(self, url: str) -> str | None:
        prefix = "https://assets.example.test/"
        return url.removeprefix(prefix) if url.startswith(prefix) else None

    async def head_object(self, object_key: str) -> ObjectMetadata:
        if object_key.startswith("pending/"):
            if not self.staging_exists:
                raise AssetUploadNotFoundError
        elif not self.final_exists:
            raise AssetUploadNotFoundError
        return ObjectMetadata(
            content_type="image/png",
            size_bytes=len(self.data),
            etag='"test-etag"',
        )

    async def read_object(self, object_key: str, etag: str, max_bytes: int) -> bytes:
        assert etag == '"test-etag"'
        assert max_bytes == 5 * 1024 * 1024
        return self.data

    async def promote_object(
        self,
        source_key: str,
        destination_key: str,
        content_type: str,
    ) -> None:
        self.promoted = (source_key, destination_key, content_type)
        self.staging_exists = False
        self.final_exists = True

    async def delete_object(self, object_key: str) -> None:
        self.deleted.append(object_key)


def configure_test_app(monkeypatch: Any, storage: FakeAssetStorage) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[admin_auth_module.admin_auth] = lambda: admin_auth_module.AdminUser(
        id=ADMIN_ID,
        username="admin@mail.com",
        token_version=1,
    )
    app.dependency_overrides[get_pool] = lambda: DummyPool()
    app.dependency_overrides[get_asset_storage] = lambda: storage
    return app


def test_admin_can_create_product_image_upload(monkeypatch: Any) -> None:
    from backend.apps.assets import service

    monkeypatch.setattr(service, "uuid4", lambda: UPLOAD_ID)
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    before_request = datetime.now(UTC)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/assets/uploads",
                json={
                    "purpose": "product_image",
                    "content_type": "image/png",
                    "size_bytes": len(storage.data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["upload_id"] == str(UPLOAD_ID)
    assert response.json()["purpose"] == "product_image"
    assert response.json()["upload_url"] == "https://r2.example.test/presigned-put"
    assert response.json()["method"] == "PUT"
    assert response.json()["headers"] == {"Content-Type": "image/png"}
    assert datetime.fromisoformat(response.json()["expires_at"]) > before_request
    assert storage.created_upload == (
        f"pending/products/images/{UPLOAD_ID}",
        "image/png",
        900,
    )


def test_admin_can_complete_product_image_upload(monkeypatch: Any) -> None:
    data = png_bytes(width=120, height=90)
    storage = FakeAssetStorage(data)
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "product_image",
                    "content_type": "image/png",
                    "size_bytes": len(data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    final_key = f"products/images/{UPLOAD_ID}.png"
    assert response.status_code == 200
    assert response.json() == {
        "id": str(UPLOAD_ID),
        "purpose": "product_image",
        "object_key": final_key,
        "url": f"https://assets.example.test/{final_key}",
        "content_type": "image/png",
        "size_bytes": len(data),
        "metadata": {"type": "image", "width": 120, "height": 90},
    }
    assert storage.promoted == (
        f"pending/products/images/{UPLOAD_ID}",
        final_key,
        "image/png",
    )


def test_completing_product_image_upload_is_idempotent(monkeypatch: Any) -> None:
    data = png_bytes()
    storage = FakeAssetStorage(data)
    storage.staging_exists = False
    storage.final_exists = True
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "product_image",
                    "content_type": "image/png",
                    "size_bytes": len(data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["metadata"]["width"] == 32
    assert storage.promoted is None


def test_complete_product_image_rejects_disguised_file(monkeypatch: Any) -> None:
    storage = FakeAssetStorage(b"this is not a PNG")
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "product_image",
                    "content_type": "image/png",
                    "size_bytes": len(storage.data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json() == {"detail": "Uploaded file is not a valid image"}
    assert storage.deleted == [f"pending/products/images/{UPLOAD_ID}"]
    assert storage.promoted is None


def test_complete_product_image_rejects_size_mismatch(monkeypatch: Any) -> None:
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "product_image",
                    "content_type": "image/png",
                    "size_bytes": len(storage.data) - 1,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json() == {"detail": "Uploaded asset size does not match the request"}
    assert storage.deleted == [f"pending/products/images/{UPLOAD_ID}"]


def test_product_image_upload_rejects_unsupported_content_type(monkeypatch: Any) -> None:
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/assets/uploads",
                json={
                    "purpose": "product_image",
                    "content_type": "image/svg+xml",
                    "size_bytes": 1000,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert storage.created_upload is None


def test_product_image_policy_rejects_oversized_asset(monkeypatch: Any) -> None:
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/assets/uploads",
                json={
                    "purpose": "product_image",
                    "content_type": "image/png",
                    "size_bytes": 5 * 1024 * 1024 + 1,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json() == {"detail": "Asset exceeds the 5 MiB limit"}
    assert storage.created_upload is None


def test_admin_can_create_subscription_plan_image_upload(monkeypatch: Any) -> None:
    from backend.apps.assets import service

    monkeypatch.setattr(service, "uuid4", lambda: UPLOAD_ID)
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/assets/uploads",
                json={
                    "purpose": "subscription_plan_image",
                    "content_type": "image/png",
                    "size_bytes": len(storage.data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["upload_id"] == str(UPLOAD_ID)
    assert response.json()["purpose"] == "subscription_plan_image"
    assert response.json()["headers"] == {"Content-Type": "image/png"}
    assert storage.created_upload == (
        f"pending/subscription-plans/images/{UPLOAD_ID}",
        "image/png",
        900,
    )


def test_admin_can_complete_subscription_plan_image_upload(monkeypatch: Any) -> None:
    data = png_bytes(width=640, height=360)
    storage = FakeAssetStorage(data)
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "subscription_plan_image",
                    "content_type": "image/png",
                    "size_bytes": len(data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    final_key = f"subscription-plans/images/{UPLOAD_ID}.png"
    assert response.status_code == 200
    assert response.json() == {
        "id": str(UPLOAD_ID),
        "purpose": "subscription_plan_image",
        "object_key": final_key,
        "url": f"https://assets.example.test/{final_key}",
        "content_type": "image/png",
        "size_bytes": len(data),
        "metadata": {"type": "image", "width": 640, "height": 360},
    }
    assert storage.promoted == (
        f"pending/subscription-plans/images/{UPLOAD_ID}",
        final_key,
        "image/png",
    )


def test_completing_subscription_plan_image_upload_is_idempotent(monkeypatch: Any) -> None:
    data = png_bytes()
    storage = FakeAssetStorage(data)
    storage.staging_exists = False
    storage.final_exists = True
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "subscription_plan_image",
                    "content_type": "image/png",
                    "size_bytes": len(data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["object_key"] == f"subscription-plans/images/{UPLOAD_ID}.png"
    assert storage.promoted is None


def test_complete_subscription_plan_image_rejects_disguised_file(monkeypatch: Any) -> None:
    storage = FakeAssetStorage(b"this is not a PNG")
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete",
                json={
                    "purpose": "subscription_plan_image",
                    "content_type": "image/png",
                    "size_bytes": len(storage.data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json() == {"detail": "Uploaded file is not a valid image"}
    assert storage.deleted == [f"pending/subscription-plans/images/{UPLOAD_ID}"]
    assert storage.promoted is None


@pytest.mark.parametrize(
    ("content_type", "size_bytes", "detail"),
    [
        ("image/svg+xml", 1000, "Content type is not allowed for this asset purpose"),
        ("image/png", 5 * 1024 * 1024 + 1, "Asset exceeds the 5 MiB limit"),
    ],
)
def test_subscription_plan_image_policy_rejects_invalid_upload(
    monkeypatch: Any,
    content_type: str,
    size_bytes: int,
    detail: str,
) -> None:
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/admin/assets/uploads",
                json={
                    "purpose": "subscription_plan_image",
                    "content_type": content_type,
                    "size_bytes": size_bytes,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert storage.created_upload is None


def test_asset_deletion_only_removes_keys_managed_by_the_purpose() -> None:
    from backend.apps.assets.service import delete_asset_urls, delete_product_image_urls

    product_url = f"https://assets.example.test/products/images/{UPLOAD_ID}.jpg"
    plan_url = f"https://assets.example.test/subscription-plans/images/{UPLOAD_ID}.webp"
    unmanaged_urls = [
        "https://assets.example.test/products/images/not-a-uuid.jpg",
        f"https://assets.example.test/subscription-plans/images/{UPLOAD_ID}.gif",
        f"https://other.example.test/subscription-plans/images/{UPLOAD_ID}.png",
    ]
    urls = [product_url, plan_url, *unmanaged_urls]

    product_storage = FakeAssetStorage(b"")
    asyncio.run(delete_product_image_urls(product_storage, urls))
    assert product_storage.deleted == [f"products/images/{UPLOAD_ID}.jpg"]

    plan_storage = FakeAssetStorage(b"")
    asyncio.run(delete_asset_urls(plan_storage, AssetPurpose.SUBSCRIPTION_PLAN_IMAGE, urls))
    assert plan_storage.deleted == [f"subscription-plans/images/{UPLOAD_ID}.webp"]


@pytest.mark.parametrize(
    "path",
    ["/api/v1/admin/assets/uploads", f"/api/v1/admin/assets/uploads/{UPLOAD_ID}/complete"],
)
def test_admin_asset_api_rejects_owner_scoped_user_avatar_purpose(
    monkeypatch: Any,
    path: str,
) -> None:
    storage = FakeAssetStorage(png_bytes())
    app = configure_test_app(monkeypatch, storage)

    try:
        with TestClient(app) as client:
            response = client.post(
                path,
                json={
                    "purpose": "user_avatar",
                    "content_type": "image/png",
                    "size_bytes": len(storage.data),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert "product_image" in response.text
    assert storage.created_upload is None
    assert storage.promoted is None
