import asyncio
import logging
from datetime import UTC, datetime
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.apps.assets.dependencies import get_asset_storage
from backend.apps.assets.exceptions import (
    AssetStorageUnavailableError,
    AssetUploadNotFoundError,
)
from backend.apps.assets.schemas import AssetPurpose
from backend.apps.assets.storage import ObjectMetadata
from backend.config.database import get_pool
from backend.config.settings import Settings, get_settings
from fastapi.testclient import TestClient
from PIL import Image

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
OTHER_USER_ID = UUID("50000000-0000-0000-0000-000000000002")
UPLOAD_ID = UUID("60000000-0000-4000-8000-000000000001")
OLD_UPLOAD_ID = UUID("60000000-0000-4000-8000-000000000002")
FIREBASE_UID = "firebase-user-uid"
USER_EMAIL = "jane@example.com"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
UPDATED_AT = datetime(2026, 2, 1, tzinfo=UTC)
PUBLIC_BASE_URL = "https://assets.example.test"
MAX_AVATAR_BYTES = 5 * 1024 * 1024

PENDING_KEY = f"pending/users/{USER_ID}/avatars/{UPLOAD_ID}"
FINAL_KEY = f"users/{USER_ID}/avatars/{UPLOAD_ID}.png"
FINAL_URL = f"{PUBLIC_BASE_URL}/{FINAL_KEY}"
OLD_KEY = f"users/{USER_ID}/avatars/{OLD_UPLOAD_ID}.jpg"
OLD_URL = f"{PUBLIC_BASE_URL}/{OLD_KEY}"


def png_bytes(width: int = 64, height: int = 64) -> bytes:
    output = BytesIO()
    Image.new("RGB", (width, height), color=(40, 120, 80)).save(output, format="PNG")
    return output.getvalue()


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def current_user(avatar_url: str | None = None) -> UserIdentity:
    return UserIdentity(
        id=USER_ID,
        firebase_uid=FIREBASE_UID,
        first_name="Jane",
        last_name="Doe",
        email=USER_EMAIL,
        registration_provider="password",
        avatar_url=avatar_url,
        sign_in_provider="password",
        roles=frozenset(),
        created_at=NOW,
        updated_at=NOW,
    )


def user_record(avatar_url: str | None) -> dict[str, object]:
    return {
        "id": USER_ID,
        "firebase_uid": FIREBASE_UID,
        "first_name": "Jane",
        "last_name": "Doe",
        "email": USER_EMAIL,
        "registration_provider": "password",
        "phone": None,
        "birth_date": None,
        "gender": None,
        "fitness_goal": None,
        "avatar_url": avatar_url,
        "is_active": True,
        "created_at": NOW,
        "updated_at": NOW,
    }


class AvatarPool:
    def __init__(self, avatar_url: str | None = None) -> None:
        self.record = user_record(avatar_url)
        self.queries: list[tuple[str, tuple[object, ...]]] = []

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        self.queries.append((query, args))
        assert "UPDATE users" in query
        assert "SET avatar_url = $2" in query
        assert "FOR UPDATE" in query
        assert "previous.previous_avatar_url" in query
        assert args[0] == USER_ID
        previous_avatar_url = self.record["avatar_url"]
        self.record["avatar_url"] = args[1]
        self.record["updated_at"] = UPDATED_AT
        return {**self.record, "previous_avatar_url": previous_avatar_url}

    async def fetchval(self, query: str, *args: object) -> object:
        self.queries.append((query, args))
        assert "UPDATE users" in query
        assert "SET avatar_url = NULL" in query
        assert "FOR UPDATE" in query
        assert args == (USER_ID,)
        previous_avatar_url = self.record["avatar_url"]
        if previous_avatar_url is None:
            return None
        self.record["avatar_url"] = None
        return previous_avatar_url


class FakeAvatarStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}
        self.created_upload: tuple[str, str, int] | None = None
        self.promoted: list[tuple[str, str, str]] = []
        self.deleted: list[str] = []
        self.delete_error: Exception | None = None

    def create_upload_url(self, object_key: str, content_type: str, expires_in: int) -> str:
        self.created_upload = (object_key, content_type, expires_in)
        return "https://r2.example.test/presigned-put"

    def public_url(self, object_key: str) -> str:
        return f"{PUBLIC_BASE_URL}/{object_key}"

    def object_key_from_public_url(self, url: str) -> str | None:
        prefix = f"{PUBLIC_BASE_URL}/"
        return url.removeprefix(prefix) if url.startswith(prefix) else None

    async def head_object(self, object_key: str) -> ObjectMetadata:
        if object_key not in self.objects:
            raise AssetUploadNotFoundError
        content_type, data = self.objects[object_key]
        return ObjectMetadata(content_type=content_type, size_bytes=len(data), etag='"etag"')

    async def read_object(self, object_key: str, etag: str, max_bytes: int) -> bytes:
        assert etag == '"etag"'
        assert max_bytes == MAX_AVATAR_BYTES
        return self.objects[object_key][1]

    async def promote_object(
        self,
        source_key: str,
        destination_key: str,
        content_type: str,
    ) -> None:
        self.promoted.append((source_key, destination_key, content_type))
        _, data = self.objects.pop(source_key)
        self.objects[destination_key] = (content_type, data)

    async def delete_object(self, object_key: str) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(object_key)
        self.objects.pop(object_key, None)


def avatar_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"r2_upload_url_expire_seconds": 600}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def configure_test_app(
    monkeypatch: Any,
    *,
    pool: object | None = None,
    storage: FakeAvatarStorage | None = None,
    settings: Settings | None = None,
    authenticated: bool = True,
    user_avatar_url: str | None = None,
) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_pool] = lambda: pool or DummyPool()
    resolved_settings = settings or avatar_settings()
    app.dependency_overrides[get_settings] = lambda: resolved_settings
    if storage is not None:
        app.dependency_overrides[get_asset_storage] = lambda: storage
    if authenticated:
        app.dependency_overrides[get_current_user] = lambda: current_user(user_avatar_url)
    return app


def send(app: Any, method: str, path: str, json: object | None = None) -> Any:
    try:
        with TestClient(app) as client:
            return client.request(method, path, json=json)
    finally:
        app.dependency_overrides.clear()


def test_read_current_user_includes_avatar_url(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, user_avatar_url=OLD_URL)

    response = send(app, "GET", "/api/v1/accounts/me")

    assert response.status_code == 200
    assert response.json()["avatar_url"] == OLD_URL


def test_create_avatar_upload_returns_presigned_upload(monkeypatch: Any) -> None:
    from backend.apps.assets import service

    monkeypatch.setattr(service, "uuid4", lambda: UPLOAD_ID)
    storage = FakeAvatarStorage()
    app = configure_test_app(monkeypatch, storage=storage)

    before_request = datetime.now(UTC)
    response = send(
        app,
        "POST",
        "/api/v1/accounts/me/avatar/uploads",
        json={"content_type": "image/png", "size_bytes": 2048},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["upload_id"] == str(UPLOAD_ID)
    assert body["purpose"] == "user_avatar"
    assert body["upload_url"] == "https://r2.example.test/presigned-put"
    assert body["method"] == "PUT"
    assert body["headers"] == {"Content-Type": "image/png"}
    assert datetime.fromisoformat(body["expires_at"]) > before_request
    assert storage.created_upload == (PENDING_KEY, "image/png", 600)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (
            {"content_type": "image/svg+xml", "size_bytes": 1000},
            "Content type is not allowed for this asset purpose",
        ),
        (
            {"content_type": "image/gif", "size_bytes": 1000},
            "Content type is not allowed for this asset purpose",
        ),
        (
            {"content_type": "image/png", "size_bytes": MAX_AVATAR_BYTES + 1},
            "Asset exceeds the 5 MiB limit",
        ),
        ({"content_type": "image/png", "size_bytes": 0}, "greater than or equal to 1"),
        ({"content_type": "image/png"}, "Field required"),
        (
            {"purpose": "product_image", "content_type": "image/png", "size_bytes": 1000},
            "Extra inputs are not permitted",
        ),
    ],
)
def test_create_avatar_upload_rejects_invalid_requests(
    monkeypatch: Any,
    payload: dict[str, object],
    message: str,
) -> None:
    storage = FakeAvatarStorage()
    app = configure_test_app(monkeypatch, storage=storage)

    response = send(app, "POST", "/api/v1/accounts/me/avatar/uploads", json=payload)

    assert response.status_code == 422
    assert message in response.text
    assert storage.created_upload is None


def test_complete_avatar_upload_sets_avatar_and_deletes_previous(monkeypatch: Any) -> None:
    data = png_bytes(width=256, height=200)
    storage = FakeAvatarStorage()
    storage.objects[PENDING_KEY] = ("image/png", data)
    storage.objects[OLD_KEY] = ("image/jpeg", b"old avatar")
    pool = AvatarPool(avatar_url=OLD_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(
        app,
        "POST",
        f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
        json={"content_type": "image/png", "size_bytes": len(data)},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(USER_ID)
    assert body["avatar_url"] == FINAL_URL
    assert body["updated_at"] == "2026-02-01T00:00:00Z"
    assert storage.promoted == [(PENDING_KEY, FINAL_KEY, "image/png")]
    assert storage.deleted == [OLD_KEY]
    assert FINAL_KEY in storage.objects
    assert len(pool.queries) == 1
    assert pool.queries[0][1] == (USER_ID, FINAL_URL)


def test_complete_avatar_upload_succeeds_when_old_object_delete_fails(
    monkeypatch: Any,
    caplog: Any,
) -> None:
    data = png_bytes()
    storage = FakeAvatarStorage()
    storage.objects[PENDING_KEY] = ("image/png", data)
    storage.delete_error = AssetStorageUnavailableError()
    pool = AvatarPool(avatar_url=OLD_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    with caplog.at_level(logging.WARNING, logger="backend.apps.accounts.avatar_service"):
        response = send(
            app,
            "POST",
            f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
            json={"content_type": "image/png", "size_bytes": len(data)},
        )

    assert response.status_code == 200
    assert response.json()["avatar_url"] == FINAL_URL
    assert pool.record["avatar_url"] == FINAL_URL
    assert any(
        "Could not delete replaced avatar object" in record.getMessage()
        for record in caplog.records
    )


def test_complete_avatar_upload_rejects_upload_from_another_user(monkeypatch: Any) -> None:
    data = png_bytes()
    other_pending_key = f"pending/users/{OTHER_USER_ID}/avatars/{UPLOAD_ID}"
    other_final_key = f"users/{OTHER_USER_ID}/avatars/{UPLOAD_ID}.png"
    storage = FakeAvatarStorage()
    storage.objects[other_pending_key] = ("image/png", data)
    pool = AvatarPool(avatar_url=OLD_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(
        app,
        "POST",
        f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
        json={"content_type": "image/png", "size_bytes": len(data)},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Asset upload not found"}
    assert storage.promoted == []
    assert storage.deleted == []
    assert other_pending_key in storage.objects
    assert other_final_key not in storage.objects
    assert pool.queries == []
    assert pool.record["avatar_url"] == OLD_URL


def test_completing_avatar_upload_is_idempotent(monkeypatch: Any) -> None:
    data = png_bytes()
    storage = FakeAvatarStorage()
    storage.objects[FINAL_KEY] = ("image/png", data)
    pool = AvatarPool(avatar_url=FINAL_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(
        app,
        "POST",
        f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
        json={"content_type": "image/png", "size_bytes": len(data)},
    )

    assert response.status_code == 200
    assert response.json()["avatar_url"] == FINAL_URL
    assert storage.promoted == []
    assert storage.deleted == []
    assert FINAL_KEY in storage.objects


def test_complete_avatar_upload_rejects_invalid_image(monkeypatch: Any) -> None:
    data = b"this is not a PNG"
    storage = FakeAvatarStorage()
    storage.objects[PENDING_KEY] = ("image/png", data)
    pool = AvatarPool(avatar_url=OLD_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(
        app,
        "POST",
        f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
        json={"content_type": "image/png", "size_bytes": len(data)},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Uploaded file is not a valid image"}
    assert storage.deleted == [PENDING_KEY]
    assert storage.promoted == []
    assert pool.queries == []


def test_complete_avatar_upload_rejects_oversized_dimensions(monkeypatch: Any) -> None:
    data = png_bytes(width=4097, height=1)
    storage = FakeAvatarStorage()
    storage.objects[PENDING_KEY] = ("image/png", data)
    pool = AvatarPool()
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(
        app,
        "POST",
        f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
        json={"content_type": "image/png", "size_bytes": len(data)},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Asset image dimensions cannot exceed 4096px"}
    assert pool.queries == []


def test_delete_avatar_clears_url_and_deletes_object(monkeypatch: Any) -> None:
    storage = FakeAvatarStorage()
    storage.objects[OLD_KEY] = ("image/jpeg", b"old avatar")
    pool = AvatarPool(avatar_url=OLD_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(app, "DELETE", "/api/v1/accounts/me/avatar")

    assert response.status_code == 204
    assert response.content == b""
    assert pool.record["avatar_url"] is None
    assert storage.deleted == [OLD_KEY]


def test_delete_avatar_without_avatar_is_a_no_op(monkeypatch: Any) -> None:
    storage = FakeAvatarStorage()
    pool = AvatarPool()
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(app, "DELETE", "/api/v1/accounts/me/avatar")

    assert response.status_code == 204
    assert storage.deleted == []


def test_delete_avatar_never_deletes_objects_outside_the_users_namespace(
    monkeypatch: Any,
) -> None:
    foreign_url = f"{PUBLIC_BASE_URL}/users/{OTHER_USER_ID}/avatars/{OLD_UPLOAD_ID}.jpg"
    storage = FakeAvatarStorage()
    pool = AvatarPool(avatar_url=foreign_url)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage)

    response = send(app, "DELETE", "/api/v1/accounts/me/avatar")

    assert response.status_code == 204
    assert pool.record["avatar_url"] is None
    assert storage.deleted == []


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        (
            "POST",
            "/api/v1/accounts/me/avatar/uploads",
            {"content_type": "image/png", "size_bytes": 1000},
        ),
        (
            "POST",
            f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
            {"content_type": "image/png", "size_bytes": 1000},
        ),
        ("DELETE", "/api/v1/accounts/me/avatar", None),
    ],
)
def test_avatar_endpoints_require_authentication(
    monkeypatch: Any,
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    storage = FakeAvatarStorage()
    pool = AvatarPool(avatar_url=OLD_URL)
    app = configure_test_app(monkeypatch, pool=pool, storage=storage, authenticated=False)

    response = send(app, method, path, json=payload)

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert storage.created_upload is None
    assert storage.deleted == []
    assert pool.queries == []


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        (
            "POST",
            "/api/v1/accounts/me/avatar/uploads",
            {"content_type": "image/png", "size_bytes": 1000},
        ),
        (
            "POST",
            f"/api/v1/accounts/me/avatar/uploads/{UPLOAD_ID}/complete",
            {"content_type": "image/png", "size_bytes": 1000},
        ),
        ("DELETE", "/api/v1/accounts/me/avatar", None),
    ],
)
def test_avatar_endpoints_return_503_when_storage_is_not_configured(
    monkeypatch: Any,
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    pool = AvatarPool(avatar_url=OLD_URL)
    settings = avatar_settings(
        r2_endpoint_url="",
        r2_access_key_id="",
        r2_secret_access_key="",
        r2_bucket_name="",
        r2_public_base_url="",
    )
    app = configure_test_app(monkeypatch, pool=pool, settings=settings)

    response = send(app, method, path, json=payload)

    assert response.status_code == 503
    assert response.json() == {"detail": "Asset storage is not configured"}
    assert pool.queries == []
    assert pool.record["avatar_url"] == OLD_URL


def test_avatar_url_deletion_is_scoped_to_the_owner() -> None:
    from backend.apps.assets.service import delete_asset_urls

    own_url = f"{PUBLIC_BASE_URL}/users/{USER_ID}/avatars/{UPLOAD_ID}.webp"
    urls = [
        own_url,
        f"{PUBLIC_BASE_URL}/users/{OTHER_USER_ID}/avatars/{UPLOAD_ID}.webp",
        f"{PUBLIC_BASE_URL}/users/{USER_ID}/avatars/not-a-uuid.webp",
        f"{PUBLIC_BASE_URL}/users/{USER_ID}/avatars/{UPLOAD_ID}.gif",
        f"{PUBLIC_BASE_URL}/products/images/{UPLOAD_ID}.webp",
        f"https://other.example.test/users/{USER_ID}/avatars/{UPLOAD_ID}.webp",
    ]
    storage = FakeAvatarStorage()

    asyncio.run(delete_asset_urls(storage, AssetPurpose.USER_AVATAR, urls, owner_id=USER_ID))

    assert storage.deleted == [f"users/{USER_ID}/avatars/{UPLOAD_ID}.webp"]
    with pytest.raises(RuntimeError):
        asyncio.run(delete_asset_urls(storage, AssetPurpose.USER_AVATAR, urls))
