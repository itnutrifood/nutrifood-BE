import json
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from backend.apps.admin import auth as admin_auth_module
from backend.apps.assets.dependencies import get_asset_storage
from backend.config.database import get_pool
from fastapi.testclient import TestClient

PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000001")
CATEGORY_ID = UUID("20000000-0000-0000-0000-000000000001")
NEXT_CATEGORY_ID = UUID("20000000-0000-0000-0000-000000000002")
INGREDIENT_ID = UUID("30000000-0000-0000-0000-000000000001")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
NOW = datetime(2026, 1, 1, tzinfo=UTC)
ASSET_BASE_URL = "https://assets.example.test"
EXISTING_ASSET_ID = UUID("50000000-0000-0000-0000-000000000001")
REMOVED_ASSET_ID = UUID("50000000-0000-0000-0000-000000000002")
RETAINED_ASSET_ID = UUID("50000000-0000-0000-0000-000000000003")
NEW_ASSET_ID = UUID("50000000-0000-0000-0000-000000000004")
EXISTING_IMAGE_URL = f"{ASSET_BASE_URL}/products/images/{EXISTING_ASSET_ID}.jpg"


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


class FakeProductAssetStorage:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def object_key_from_public_url(self, url: str) -> str | None:
        prefix = f"{ASSET_BASE_URL}/"
        return url.removeprefix(prefix) if url.startswith(prefix) else None

    async def delete_object(self, object_key: str) -> None:
        self.deleted.append(object_key)


def localized_text(en_us: str) -> dict[str, str]:
    return {
        "HY-AM": f"{en_us} HY",
        "EN-US": en_us,
        "RU-RU": f"{en_us} RU",
    }


def localized_words(en_us: str) -> dict[str, list[str]]:
    return {
        "HY-AM": [f"{en_us} HY"],
        "EN-US": [en_us],
        "RU-RU": [f"{en_us} RU"],
    }


def product_payload() -> dict[str, object]:
    return {
        "slug": "mediterranean-bowl",
        "title": localized_text("Mediterranean Bowl"),
        "description": localized_text("Fresh bowl"),
        "images": [
            {
                "url": "https://cdn.example.test/mediterranean-bowl.jpg",
                "width": 1200,
                "height": 900,
                "size_bytes": 450_000,
            }
        ],
        "category_ids": [str(CATEGORY_ID)],
        "image_tags": localized_words("High Protein"),
        "text_tags": localized_words("bowls"),
        "serving_size": {"EN-US": "400g (1 serving)"},
        "readiness_time_minutes": 3,
        "price": "12.99",
        "allergens": localized_words("Sesame"),
        "allergen_information": {"EN-US": "Contains Sesame."},
        "storage_delivery": {"EN-US": "Keep refrigerated."},
    }


def product_record(
    *,
    product_id: UUID = PRODUCT_ID,
    slug: str | None = "mediterranean-bowl",
    title: str | None = None,
    description: str | None = None,
    images: str | None = None,
    image_tags: str | None = None,
    text_tags: str | None = None,
    serving_size: str | None = None,
    readiness_time_minutes: int | None = 3,
    price: Decimal = Decimal("12.99"),
    allergens: str | None = None,
    allergen_information: str | None = None,
    storage_delivery: str | None = None,
    category_ids: list[UUID] | None = None,
    nutrition: Mapping[str, object] | None = None,
) -> dict[str, object]:
    return {
        **(nutrition or {}),
        "id": product_id,
        "slug": slug,
        "title": title or json.dumps(localized_text("Mediterranean Bowl")),
        "description": description or json.dumps(localized_text("Fresh bowl")),
        "images": images
        or json.dumps(
            [
                {
                    "url": "https://cdn.example.test/mediterranean-bowl.jpg",
                    "width": 1200,
                    "height": 900,
                    "size_bytes": 450_000,
                }
            ]
        ),
        "image_tags": image_tags or json.dumps(localized_words("High Protein")),
        "text_tags": text_tags or json.dumps(localized_words("bowls")),
        "serving_size": serving_size or json.dumps({"EN-US": "400g (1 serving)"}),
        "readiness_time_minutes": readiness_time_minutes,
        "price": price,
        "allergens": allergens or json.dumps(localized_words("Sesame")),
        "allergen_information": allergen_information or json.dumps({"EN-US": "Contains Sesame."}),
        "storage_delivery": storage_delivery or json.dumps({"EN-US": "Keep refrigerated."}),
        "created_at": NOW,
        "updated_at": NOW,
        "category_ids": category_ids or [CATEGORY_ID],
    }


class CreateProductPool:
    def __init__(self) -> None:
        self.insert_args: tuple[object, ...] | None = None

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "SELECT id FROM categories" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        assert args == ([CATEGORY_ID],)
        return [{"id": CATEGORY_ID}]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "INSERT INTO products" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        self.insert_args = args
        return product_record(
            slug=args[0] if isinstance(args[0], str) else None,
            title=str(args[1]),
            description=str(args[2]),
            images=str(args[3]),
            image_tags=str(args[4]),
            text_tags=str(args[5]),
            serving_size=str(args[6]),
            readiness_time_minutes=args[7] if isinstance(args[7], int) else None,
            price=args[8] if isinstance(args[8], Decimal) else Decimal(str(args[8])),
            allergens=str(args[9]),
            allergen_information=str(args[10]),
            storage_delivery=str(args[11]),
            nutrition={
                "calories_kcal": args[12],
                "protein_g": args[13],
                "carbs_g": args[14],
                "fat_g": args[15],
            },
        )


class NutritionUpdatePool:
    def __init__(self) -> None:
        self.update_query: str | None = None
        self.update_args: tuple[object, ...] | None = None

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "SELECT id FROM categories" not in query:
            raise AssertionError(f"Unexpected query: {query}")
        assert args == ([NEXT_CATEGORY_ID],)
        return [{"id": NEXT_CATEGORY_ID}]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "UPDATE products" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        self.update_query = query
        self.update_args = args
        # Simulates the final SELECT: product_categories still shows the pre-update rows.
        return product_record(
            category_ids=[CATEGORY_ID],
            nutrition={
                "calories_kcal": None,
                "protein_g": None,
                "carbs_g": Decimal("50.5"),
                "fat_g": Decimal("12.0"),
            },
        )


class ListProductPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "SELECT count(*) AS total" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        assert args == (CATEGORY_ID,)
        return {"total": 101}

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "FROM products AS p" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        assert args == (CATEGORY_ID, 50, 50)
        return [product_record()]


class UpdateProductPool:
    def __init__(self, old_images: list[dict[str, int | str]] | None = None) -> None:
        self.update_args: tuple[object, ...] | None = None
        self.old_images = old_images

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "UPDATE products" in query:
            self.update_args = args
            if "images =" in query:
                return product_record(images=str(args[1]))

            price = args[1] if isinstance(args[1], Decimal) else Decimal(str(args[1]))
            return product_record(price=price)
        if "FROM products AS p" in query:
            images = json.dumps(self.old_images) if self.old_images is not None else None
            return product_record(images=images)

        raise AssertionError(f"Unexpected query: {query}")


class DeleteProductPool:
    def __init__(self, images: list[dict[str, int | str]] | None = None) -> None:
        self.deleted_product_id: UUID | None = None
        self.images = images

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        if "FROM products AS p" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        images = json.dumps(self.images) if self.images is not None else None
        return product_record(images=images)

    async def execute(self, query: str, *args: object) -> str:
        if "DELETE FROM products" not in query:
            raise AssertionError(f"Unexpected query: {query}")

        self.deleted_product_id = args[0] if isinstance(args[0], UUID) else None
        return "DELETE 1"


class ProductIngredientsPool:
    def __init__(self, *, missing: bool = False) -> None:
        self.missing = missing
        self.write_query: str | None = None
        self.write_args: tuple[object, ...] | None = None

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "SELECT id FROM categories" in query:
            return [{"id": CATEGORY_ID}]
        if "SELECT id FROM ingredients" in query:
            assert args == ([INGREDIENT_ID],)
            return [] if self.missing else [{"id": INGREDIENT_ID}]
        raise AssertionError(f"Unexpected query: {query}")

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        self.write_query = query
        self.write_args = args
        return product_record()


def configure_test_app(
    monkeypatch: Any,
    pool: object,
    storage: FakeProductAssetStorage | None = None,
) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[admin_auth_module.admin_auth] = lambda: admin_auth_module.AdminUser(
        id=ADMIN_ID,
        username="admin@mail.com",
        token_version=1,
    )
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[get_asset_storage] = lambda: storage or FakeProductAssetStorage()
    return app


def test_admin_can_create_product(monkeypatch: Any) -> None:
    pool = CreateProductPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/admin/products", json=product_payload())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["slug"] == "mediterranean-bowl"
    assert response.json()["category_ids"] == [str(CATEGORY_ID)]
    assert pool.insert_args is not None
    assert json.loads(str(pool.insert_args[3])) == [
        {
            "url": "https://cdn.example.test/mediterranean-bowl.jpg",
            "width": 1200,
            "height": 900,
            "size_bytes": 450_000,
        }
    ]
    assert json.loads(str(pool.insert_args[4])) == localized_words("High Protein")


def test_admin_can_create_product_with_nutrition(monkeypatch: Any) -> None:
    pool = CreateProductPool()
    app = configure_test_app(monkeypatch, pool)
    payload = product_payload()
    payload.update({"calories_kcal": 420, "protein_g": "28.0", "carbs_g": 45.5, "fat_g": "12"})

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/admin/products", json=payload)
            without_nutrition = client.post("/api/v1/admin/products", json=product_payload())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["calories_kcal"] == 420
    assert response.json()["protein_g"] == "28.0"
    assert response.json()["carbs_g"] == "45.5"
    assert response.json()["fat_g"] == "12"
    # Public-only ingredient details stay out of the admin payload.
    assert "ingredients" not in response.json()

    assert without_nutrition.status_code == 201
    assert pool.insert_args is not None
    assert pool.insert_args[12:16] == (None, None, None, None)
    assert without_nutrition.json()["calories_kcal"] is None
    assert without_nutrition.json()["protein_g"] is None


def test_admin_create_product_inserts_nutrition_columns(monkeypatch: Any) -> None:
    pool = ProductIngredientsPool()
    app = configure_test_app(monkeypatch, pool)
    payload = product_payload()
    payload.update(
        {
            "calories_kcal": 420,
            "protein_g": "28.0",
            "carbs_g": 45.5,
            "fat_g": "12.0",
            "ingredient_ids": [str(INGREDIENT_ID)],
        }
    )

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/admin/products", json=payload)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert pool.write_query is not None
    assert "calories_kcal" in pool.write_query and "$16" in pool.write_query
    assert "unnest($17::uuid[]) AS category_id" in pool.write_query
    assert "unnest($18::uuid[]) AS ingredient_id" in pool.write_query
    assert pool.write_args is not None
    assert pool.write_args[12:] == (
        420,
        Decimal("28.0"),
        Decimal("45.5"),
        Decimal("12.0"),
        [CATEGORY_ID],
        [INGREDIENT_ID],
    )


def test_admin_can_update_and_clear_product_nutrition(monkeypatch: Any) -> None:
    pool = NutritionUpdatePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/products/{PRODUCT_ID}",
                json={
                    "calories_kcal": None,
                    "protein_g": None,
                    "carbs_g": "50.5",
                    "category_ids": [str(NEXT_CATEGORY_ID)],
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["calories_kcal"] is None
    assert response.json()["protein_g"] is None
    assert response.json()["carbs_g"] == "50.5"
    assert response.json()["fat_g"] == "12.0"
    # Category links written in the same statement are returned from the payload.
    assert response.json()["category_ids"] == [str(NEXT_CATEGORY_ID)]
    assert pool.update_args == (PRODUCT_ID, None, None, Decimal("50.5"), [NEXT_CATEGORY_ID])
    assert pool.update_query is not None
    assert "calories_kcal = $2, protein_g = $3, carbs_g = $4" in pool.update_query
    # The response must come from the UPDATE's RETURNING row, not the pre-update snapshot.
    assert "RETURNING *" in pool.update_query
    assert "FROM selected_product AS p" in pool.update_query
    assert "FROM products AS p" not in pool.update_query


def test_admin_product_rejects_invalid_nutrition(monkeypatch: Any) -> None:
    invalid_values: list[dict[str, object]] = [
        {"calories_kcal": -1},
        {"calories_kcal": 10_001},
        {"calories_kcal": 1.5},
        {"protein_g": "-0.1"},
        {"carbs_g": -5},
        {"fat_g": "12.25"},
        {"fat_g": "100000"},
    ]
    pool = ProductIngredientsPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            create_responses = [
                client.post("/api/v1/admin/products", json={**product_payload(), **values})
                for values in invalid_values
            ]
            update_responses = [
                client.patch(f"/api/v1/admin/products/{PRODUCT_ID}", json=values)
                for values in invalid_values
            ]
    finally:
        app.dependency_overrides.clear()

    assert [response.status_code for response in create_responses] == [422] * len(invalid_values)
    assert [response.status_code for response in update_responses] == [422] * len(invalid_values)
    assert pool.write_query is None


def test_admin_product_ingredients_are_inserted_and_replaced(monkeypatch: Any) -> None:
    pool = ProductIngredientsPool()
    app = configure_test_app(monkeypatch, pool)
    payload = product_payload()
    payload["ingredient_ids"] = [str(INGREDIENT_ID)]

    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/admin/products", json=payload)
            create_query, create_args = pool.write_query, pool.write_args
            updated = client.patch(
                f"/api/v1/admin/products/{PRODUCT_ID}",
                json={"ingredient_ids": []},
            )
            update_query, update_args = pool.write_query, pool.write_args
    finally:
        app.dependency_overrides.clear()

    assert created.status_code == 201
    assert created.json()["ingredient_ids"] == [str(INGREDIENT_ID)]
    assert create_query is not None and "INSERT INTO product_ingredients" in create_query
    assert create_args is not None and create_args[-1] == [INGREDIENT_ID]
    assert updated.status_code == 200
    assert updated.json()["ingredient_ids"] == []
    assert update_query is not None and "DELETE FROM product_ingredients" in update_query
    assert update_query is not None and "ON CONFLICT (product_id, ingredient_id)" in update_query
    assert update_args == (PRODUCT_ID, [])


def test_admin_product_rejects_unknown_or_duplicate_ingredients(monkeypatch: Any) -> None:
    pool = ProductIngredientsPool(missing=True)
    app = configure_test_app(monkeypatch, pool)
    payload = product_payload()
    payload["ingredient_ids"] = [str(INGREDIENT_ID)]

    try:
        with TestClient(app) as client:
            missing = client.post("/api/v1/admin/products", json=payload)
            payload["ingredient_ids"] = [str(INGREDIENT_ID), str(INGREDIENT_ID)]
            duplicate = client.post("/api/v1/admin/products", json=payload)
    finally:
        app.dependency_overrides.clear()

    assert missing.status_code == 404
    assert missing.json()["detail"] == "Product ingredient not found"
    assert duplicate.status_code == 422
    assert pool.write_query is None


def test_admin_can_list_products_by_category(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, ListProductPool())

    try:
        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/admin/products?category_id={CATEGORY_ID}&page=2&limit=50"
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["total"] == 101
    assert response.json()["page"] == 2
    assert response.json()["limit"] == 50
    assert response.json()["total_pages"] == 3
    assert "offset" not in response.json()
    assert response.json()["items"][0]["slug"] == "mediterranean-bowl"


def test_admin_can_update_product(monkeypatch: Any) -> None:
    pool = UpdateProductPool()
    storage = FakeProductAssetStorage()
    app = configure_test_app(monkeypatch, pool, storage)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/products/{PRODUCT_ID}",
                json={"price": "10.99"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert pool.update_args == (PRODUCT_ID, Decimal("10.99"))
    assert storage.deleted == []


def test_admin_update_product_deletes_only_removed_managed_images(monkeypatch: Any) -> None:
    removed_url = f"{ASSET_BASE_URL}/products/images/{REMOVED_ASSET_ID}.jpg"
    retained_url = f"{ASSET_BASE_URL}/products/images/{RETAINED_ASSET_ID}.webp"
    external_url = "https://legacy.example.test/external.jpg"
    old_images = [
        {"url": removed_url},
        {"url": retained_url},
        {"url": external_url},
        {"url": f"{ASSET_BASE_URL}/other/file.jpg"},
        {"url": f"{ASSET_BASE_URL}/products/images/not-managed.jpg"},
    ]
    new_images = [
        {"url": retained_url},
        {"url": f"{ASSET_BASE_URL}/products/images/{NEW_ASSET_ID}.png"},
    ]
    pool = UpdateProductPool(old_images)
    storage = FakeProductAssetStorage()
    app = configure_test_app(monkeypatch, pool, storage)

    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v1/admin/products/{PRODUCT_ID}",
                json={"images": new_images},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert [image["url"] for image in response.json()["images"]] == [
        retained_url,
        new_images[1]["url"],
    ]
    assert storage.deleted == [f"products/images/{REMOVED_ASSET_ID}.jpg"]


def test_admin_delete_product_returns_no_content(monkeypatch: Any) -> None:
    images = [
        {"url": EXISTING_IMAGE_URL},
        {"url": "https://legacy.example.test/external.jpg"},
    ]
    pool = DeleteProductPool(images)
    storage = FakeProductAssetStorage()
    app = configure_test_app(monkeypatch, pool, storage)

    try:
        with TestClient(app) as client:
            response = client.delete(f"/api/v1/admin/products/{PRODUCT_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 204
    assert response.content == b""
    assert pool.deleted_product_id == PRODUCT_ID
    assert storage.deleted == [f"products/images/{EXISTING_ASSET_ID}.jpg"]


def test_admin_product_rejects_oversized_image(monkeypatch: Any) -> None:
    payload = product_payload()
    payload["images"] = [
        {
            "url": "https://cdn.example.test/too-large.jpg",
            "width": 1200,
            "height": 900,
            "size_bytes": 5 * 1024 * 1024 + 1,
        }
    ]
    app = configure_test_app(monkeypatch, CreateProductPool())

    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/admin/products", json=payload)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
