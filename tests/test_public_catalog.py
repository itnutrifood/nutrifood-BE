import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from backend.apps.common.pagination import decode_cursor, encode_cursor
from backend.config.database import get_pool
from fastapi.testclient import TestClient

CATEGORY_ID = UUID("00000000-0000-0000-0000-000000000001")
NEXT_CATEGORY_ID = UUID("00000000-0000-0000-0000-000000000002")
PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000001")
NEXT_PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000002")
INGREDIENT_ID = UUID("20000000-0000-0000-0000-000000000001")
NEXT_INGREDIENT_ID = UUID("20000000-0000-0000-0000-000000000002")
USER_ID = UUID("40000000-0000-0000-0000-000000000001")
SUBSCRIPTION_PLAN_ID = UUID("30000000-0000-0000-0000-000000000001")
NEXT_SUBSCRIPTION_PLAN_ID = UUID("30000000-0000-0000-0000-000000000002")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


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


def category_record(
    *,
    category_id: UUID = CATEGORY_ID,
    slug: str = "healthy-bowls",
    sort_order: int = 10,
) -> dict[str, object]:
    return {
        "id": category_id,
        "parent_id": None,
        "slug": slug,
        "name": json.dumps(localized_text("Healthy Bowls")),
        "description": json.dumps({"EN-US": "Fresh meals"}),
        "status": "active",
        "sort_order": sort_order,
        "created_at": NOW,
        "updated_at": NOW,
    }


def product_record(
    *,
    product_id: UUID = PRODUCT_ID,
    slug: str = "mediterranean-bowl",
    title: str = "Mediterranean Bowl",
    price: Decimal = Decimal("12.99"),
) -> dict[str, object]:
    return {
        "id": product_id,
        "slug": slug,
        "title": json.dumps(localized_text(title)),
        "description": json.dumps(localized_text("Fresh bowl")),
        "images": json.dumps(
            [
                {
                    "url": "https://cdn.example.test/mediterranean-bowl.jpg",
                    "width": 1200,
                    "height": 900,
                    "size_bytes": 450_000,
                }
            ]
        ),
        "image_tags": json.dumps(localized_words("High Protein")),
        "text_tags": json.dumps(localized_words("bowls")),
        "serving_size": json.dumps({"EN-US": "400g"}),
        "readiness_time_minutes": 3,
        "price": price,
        "allergens": json.dumps(localized_words("Sesame")),
        "allergen_information": json.dumps({"EN-US": "Contains sesame."}),
        "storage_delivery": json.dumps({"EN-US": "Keep refrigerated."}),
        "created_at": NOW,
        "updated_at": NOW,
        "category_ids": [CATEGORY_ID],
    }


def detailed_product_record(**kwargs: Any) -> dict[str, object]:
    """A product row as returned by PRODUCT_COLUMNS, including nutrition and ingredients."""
    return {
        **product_record(**kwargs),
        "calories_kcal": 420,
        "protein_g": Decimal("28.0"),
        "carbs_g": Decimal("45.5"),
        "fat_g": Decimal("12.0"),
        # Aggregated by ingredient id in SQL; the API orders by localized name.
        "ingredients": json.dumps(
            [
                {
                    "id": str(INGREDIENT_ID),
                    "name": {"HY-AM": "Սպանախ", "EN-US": "Spinach", "RU-RU": "Шпинат"},
                },
                {
                    "id": str(NEXT_INGREDIENT_ID),
                    "name": {"HY-AM": "Սիսեռ", "EN-US": "Chickpeas", "RU-RU": "Нут"},
                },
            ]
        ),
    }


def product_search_record(
    *,
    product_id: UUID = PRODUCT_ID,
    slug: str = "mediterranean-bowl",
    title: str = "Mediterranean Bowl",
    exact_title_rank: int = 1,
    title_match_rank: int = 1,
    search_rank: Decimal = Decimal("0.765432"),
) -> dict[str, object]:
    return {
        **product_record(product_id=product_id, slug=slug, title=title),
        "exact_title_rank": exact_title_rank,
        "title_match_rank": title_match_rank,
        "search_rank": search_rank,
    }


def subscription_daily_schedule() -> list[dict[str, object]]:
    return [
        {
            "time": "08:00",
            "label": localized_text("Breakfast"),
            "meal_name": localized_text("Protein oats"),
            "calories_kcal": 420,
        },
        {
            "time": "11:00",
            "label": localized_text("Snack"),
            "meal_name": {"EN-US": "Greek yogurt"},
        },
        {"time": "13:30", "label": localized_text("Lunch"), "calories_kcal": 650},
    ]


def subscription_record(
    *,
    subscription_plan_id: UUID = SUBSCRIPTION_PLAN_ID,
    slug: str = "protein-pack",
    price: Decimal = Decimal("129.00"),
    sort_order: int = 20,
    daily_schedule: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "id": subscription_plan_id,
        "slug": slug,
        "name": json.dumps(localized_text("Protein Pack")),
        "description": json.dumps({"EN-US": "High-protein meals"}),
        "price": price,
        "billing_interval": json.dumps(localized_text("week")),
        "meal_count_label": json.dumps({"EN-US": "7 meals"}),
        "is_popular": True,
        "status": "active",
        "sort_order": sort_order,
        "additional_info": json.dumps(localized_words("45g+ protein per meal")),
        "tagline": json.dumps(localized_text("Engineered for peak performance")),
        "highlights": json.dumps(localized_words("42g+ protein")),
        "perks": json.dumps(
            {
                "EN-US": ["Free delivery", "Cancel or pause anytime"],
                "RU-RU": ["Free delivery RU"],
            }
        ),
        "badge": "best_value",
        "image_url": "https://cdn.example.test/subscription-plans/images/protein-pack.webp",
        "daily_schedule": json.dumps(
            subscription_daily_schedule() if daily_schedule is None else daily_schedule
        ),
        "created_at": NOW,
        "updated_at": NOW,
    }


def sample_meal_record(
    *,
    subscription_plan_id: UUID = SUBSCRIPTION_PLAN_ID,
    product_id: UUID = PRODUCT_ID,
    slug: str | None = "mediterranean-bowl",
    title: str = "Mediterranean Bowl",
    image_url: str | None = "https://cdn.example.test/mediterranean-bowl.jpg",
    price: Decimal = Decimal("12.99"),
) -> dict[str, object]:
    return {
        "subscription_plan_id": subscription_plan_id,
        "id": product_id,
        "slug": slug,
        "title": json.dumps(localized_text(title)),
        "image_url": image_url,
        "price": price,
    }


def configure_test_app(monkeypatch: Any, pool: object) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_pool] = lambda: pool
    return app


class PublicCategoryListPool:
    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "count(*)" in query or "OFFSET" in query:
            raise AssertionError(f"Unexpected pagination query: {query}")

        assert "status = $1::category_status" in query
        assert "parent_id IS NULL" in query
        assert "ORDER BY sort_order, slug, id" in query
        assert args == ("active", 2)
        return [
            category_record(),
            category_record(
                category_id=NEXT_CATEGORY_ID,
                slug="juices",
                sort_order=20,
            ),
        ]


class PublicCategoryReadPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "FROM categories" in query
        assert "status = $2::category_status" in query
        assert args == (CATEGORY_ID, "active")
        return category_record()


class UnexpectedFetchPool:
    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        raise AssertionError(f"Unexpected query: {query} {args}")


class PublicProductListPool:
    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "count(*)" in query or "OFFSET" in query:
            raise AssertionError(f"Unexpected pagination query: {query}")

        assert "INNER JOIN categories AS c ON c.id = pc.category_id" in query
        assert "p.created_at < $3" in query
        assert args == (CATEGORY_ID, "active", NOW, PRODUCT_ID, 2)
        return [product_record()]


class PublicProductPriceListPool:
    def __init__(self) -> None:
        self.call_count = 0

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        self.call_count += 1
        assert "ORDER BY p.price ASC, p.id" in query
        if self.call_count == 1:
            assert args == (2,)
            return [
                product_record(price=Decimal("9.99")),
                product_record(
                    product_id=NEXT_PRODUCT_ID,
                    slug="fresh-bowl",
                    title="Fresh Bowl",
                    price=Decimal("19.99"),
                ),
            ]

        assert "p.price > $1" in query
        assert "p.price = $1 AND p.id > $2" in query
        assert args == (Decimal("9.99"), PRODUCT_ID, 2)
        return [
            product_record(
                product_id=NEXT_PRODUCT_ID,
                slug="fresh-bowl",
                title="Fresh Bowl",
                price=Decimal("19.99"),
            )
        ]


class PublicProductPriceDescendingPool:
    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "ORDER BY p.price DESC, p.id" in query
        assert args == (2,)
        return [product_record(price=Decimal("19.99"))]


class PublicProductSlugReadPool:
    def __init__(self, *, found: bool = True) -> None:
        self.found = found

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "FROM products AS p" in query
        assert "WHERE p.slug = $1" in query
        assert args == ("mediterranean-bowl",)
        return product_record() if self.found else None


class PublicProductSearchPool:
    def __init__(self) -> None:
        self.call_count = 0

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        self.call_count += 1
        if "count(*)" in query or "OFFSET" in query:
            raise AssertionError(f"Unexpected pagination query: {query}")

        assert "to_tsquery" in query
        assert "tsvector_to_array" in query
        assert "quote_literal(lexeme) || ':*'" in query
        assert "'pg_catalog.english'::regconfig" in query
        assert "p.search_vector_en_us @@ search_query.query" in query
        assert "p.title ->> 'EN-US'" in query
        assert "INNER JOIN categories AS c ON c.id = pc.category_id" in query
        assert query.index("p.exact_title_rank DESC") < query.index("p.title_match_rank DESC")
        assert query.index("p.title_match_rank DESC") < query.index("p.search_rank DESC")

        next_record = product_search_record(
            product_id=NEXT_PRODUCT_ID,
            slug="fresh-bowl",
            title="Fresh Bowl",
            exact_title_rank=0,
            title_match_rank=0,
            search_rank=Decimal("0.123456"),
        )
        if self.call_count == 1:
            assert args == ("Mediterranean Bow", CATEGORY_ID, "active", 2)
            return [product_search_record(), next_record]

        assert "p.exact_title_rank < $4" in query
        assert "p.title_match_rank < $5" in query
        assert "p.search_rank < $6" in query
        assert args == (
            "Mediterranean Bow",
            CATEGORY_ID,
            "active",
            1,
            1,
            Decimal("0.765432"),
            NOW,
            PRODUCT_ID,
            2,
        )
        return [next_record]


class PublicProductLanguageSearchPool:
    def __init__(self, configuration: str, vector_column: str, title_key: str) -> None:
        self.configuration = configuration
        self.vector_column = vector_column
        self.title_key = title_key

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert f"'{self.configuration}'::regconfig" in query
        assert f"p.{self.vector_column} @@ search_query.query" in query
        assert f"p.title ->> '{self.title_key}'" in query
        assert args == ("meal", 2)
        return []


class PublicProductDetailsPool:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        self.queries.append(query)
        assert "FROM products AS p" in query
        return [
            detailed_product_record(),
            product_record(product_id=NEXT_PRODUCT_ID, slug="fresh-bowl"),
        ]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        self.queries.append(query)
        assert "FROM products AS p" in query
        assert args == (PRODUCT_ID,) or args == ("mediterranean-bowl",)
        return detailed_product_record()


def test_public_products_include_ingredients_and_nutrition(monkeypatch: Any) -> None:
    pool = PublicProductDetailsPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            listed = client.get("/api/v1/en-us/products?limit=2")
            list_queries = list(pool.queries)
            by_id = client.get(f"/api/v1/ru-ru/products/{PRODUCT_ID}")
            by_slug = client.get("/api/v1/hy-am/products/by-slug/mediterranean-bowl")
    finally:
        app.dependency_overrides.clear()

    assert listed.status_code == 200
    first, second = listed.json()["items"]
    assert first["ingredients"] == [
        {"id": str(NEXT_INGREDIENT_ID), "name": "Chickpeas"},
        {"id": str(INGREDIENT_ID), "name": "Spinach"},
    ]
    assert first["user_blacklisted_ingredients_matches"] == []
    assert first["calories_kcal"] == 420
    assert first["protein_g"] == "28.0"
    assert first["carbs_g"] == "45.5"
    assert first["fat_g"] == "12.0"
    assert first["price"] == "12.99"
    assert second["ingredients"] == []
    assert second["calories_kcal"] is None
    assert second["protein_g"] is None
    assert second["carbs_g"] is None
    assert second["fat_g"] is None

    # Ingredients are aggregated in the product query itself: one query per page, no N+1.
    assert len(list_queries) == 1
    assert "jsonb_build_object('id', ingredient.id, 'name', ingredient.name)" in list_queries[0]
    assert "ORDER BY ingredient.id" in list_queries[0]
    assert "p.calories_kcal" in list_queries[0]
    assert "p.fat_g" in list_queries[0]

    assert by_id.status_code == 200
    assert by_id.json()["ingredients"] == [
        {"id": str(NEXT_INGREDIENT_ID), "name": "Нут"},
        {"id": str(INGREDIENT_ID), "name": "Шпинат"},
    ]
    assert by_id.json()["protein_g"] == "28.0"
    assert by_slug.status_code == 200
    assert by_slug.json()["ingredients"] == [
        {"id": str(NEXT_INGREDIENT_ID), "name": "Սիսեռ"},
        {"id": str(INGREDIENT_ID), "name": "Սպանախ"},
    ]
    assert by_slug.json()["calories_kcal"] == 420


class BlacklistedProductPool:
    def __init__(self) -> None:
        self.match_requests = 0

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "SELECT pi.product_id, i.id AS ingredient_id" in query:
            self.match_requests += 1
            assert "preference.preference = 'blacklisted'" in query
            assert args in (
                ([PRODUCT_ID, NEXT_PRODUCT_ID], USER_ID, "RU-RU"),
                ([PRODUCT_ID], USER_ID, "RU-RU"),
            )
            return [{"product_id": PRODUCT_ID, "ingredient_id": INGREDIENT_ID, "name": "Арахис"}]
        assert "FROM products AS p" in query
        return [
            detailed_product_record(),
            product_record(product_id=NEXT_PRODUCT_ID, slug="fresh-bowl"),
        ]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        assert "FROM products AS p" in query
        assert args == (PRODUCT_ID,) or args == ("mediterranean-bowl",)
        return detailed_product_record()


def test_authenticated_product_list_and_details_show_localized_blacklist_matches(
    monkeypatch: Any,
) -> None:
    from backend.apps.accounts.dependencies import get_optional_current_user

    pool = BlacklistedProductPool()
    app = configure_test_app(monkeypatch, pool)
    app.dependency_overrides[get_optional_current_user] = lambda: type(
        "User", (), {"id": USER_ID}
    )()

    try:
        with TestClient(app) as client:
            listed = client.get("/api/v1/ru-ru/products?limit=2")
            by_id = client.get(f"/api/v1/ru-ru/products/{PRODUCT_ID}")
            by_slug = client.get("/api/v1/ru-ru/products/by-slug/mediterranean-bowl")
    finally:
        app.dependency_overrides.clear()

    expected = [{"id": str(INGREDIENT_ID), "name": "Арахис"}]
    assert listed.status_code == 200
    assert listed.json()["items"][0]["user_blacklisted_ingredients_matches"] == expected
    assert listed.json()["items"][1]["user_blacklisted_ingredients_matches"] == []
    assert by_id.status_code == 200
    assert by_id.json()["user_blacklisted_ingredients_matches"] == expected
    assert by_slug.status_code == 200
    assert by_slug.json()["user_blacklisted_ingredients_matches"] == expected
    assert [item["name"] for item in by_slug.json()["ingredients"]] == ["Нут", "Шпинат"]
    assert pool.match_requests == 3


class PublicSubscriptionListPool:
    def __init__(self) -> None:
        self.sample_meal_lookups: list[tuple[object, ...]] = []

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if "count(*)" in query or "OFFSET" in query:
            raise AssertionError(f"Unexpected pagination query: {query}")

        if "FROM subscription_plan_products AS spp" in query:
            assert "ORDER BY spp.subscription_plan_id, spp.position" in query
            self.sample_meal_lookups.append(args)
            return [
                sample_meal_record(
                    product_id=NEXT_PRODUCT_ID,
                    slug=None,
                    title="Chicken Bowl",
                    image_url=None,
                    price=Decimal("10.50"),
                ),
                sample_meal_record(),
            ]

        assert "status = $1::subscription_plan_status" in query
        assert "is_popular = $2" in query
        assert "ORDER BY sort_order, price, slug, id" in query
        assert args == ("active", True, 2)
        return [
            subscription_record(),
            subscription_record(
                subscription_plan_id=NEXT_SUBSCRIPTION_PLAN_ID,
                slug="family-pack",
                price=Decimal("199.00"),
                sort_order=30,
            ),
        ]


class PublicSubscriptionReadPool:
    def __init__(self, *, daily_schedule: list[dict[str, object]] | None = None) -> None:
        self.sample_meal_lookups: list[tuple[object, ...]] = []
        self.daily_schedule = daily_schedule

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "FROM subscription_plans" in query
        assert "daily_schedule" in query
        assert "status = $2::subscription_plan_status" in query
        assert args == (SUBSCRIPTION_PLAN_ID, "active")
        return subscription_record(daily_schedule=self.daily_schedule)

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        assert "FROM subscription_plan_products AS spp" in query
        assert "INNER JOIN products AS p ON p.id = spp.product_id" in query
        self.sample_meal_lookups.append(args)
        return [sample_meal_record()]


class PublicSubscriptionReadNotFoundPool:
    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        assert "FROM subscription_plans" in query
        assert "status = $2::subscription_plan_status" in query
        assert args == (SUBSCRIPTION_PLAN_ID, "active")
        return None


def test_public_categories_use_cursor_pagination(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, PublicCategoryListPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/ru-ru/categories?root_only=true&limit=1")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["limit"] == 1
    assert len(payload["items"]) == 1
    assert payload["items"][0]["slug"] == "healthy-bowls"
    assert payload["items"][0]["name"] == "Healthy Bowls RU"
    assert payload["items"][0]["description"] is None
    assert payload["next_cursor"] is not None
    assert decode_cursor(str(payload["next_cursor"])) == {
        "sort_order": 10,
        "slug": "healthy-bowls",
        "id": str(CATEGORY_ID),
    }


def test_public_category_read_requires_active_category(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, PublicCategoryReadPool())

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/hy-am/categories/{CATEGORY_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["id"] == str(CATEGORY_ID)
    assert response.json()["name"] == "Healthy Bowls HY"


def test_public_categories_reject_invalid_cursor(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, UnexpectedFetchPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/en-us/categories?cursor=not-a-cursor")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["detail"] == "Invalid cursor"


def test_public_products_filter_by_active_category_with_cursor(monkeypatch: Any) -> None:
    cursor = encode_cursor({"created_at": NOW, "id": str(PRODUCT_ID)})
    app = configure_test_app(monkeypatch, PublicProductListPool())

    try:
        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/hy-am/products?category_id={CATEGORY_ID}&limit=1&cursor={cursor}"
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["next_cursor"] is None
    assert payload["items"][0]["slug"] == "mediterranean-bowl"
    assert payload["items"][0]["title"] == "Mediterranean Bowl HY"
    assert payload["items"][0]["serving_size"] is None


def test_public_products_sort_by_price_across_cursor_pages(monkeypatch: Any) -> None:
    pool = PublicProductPriceListPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            first_response = client.get("/api/v1/en-us/products?sort=price_asc&limit=1")
            cursor = first_response.json()["next_cursor"]
            second_response = client.get(
                "/api/v1/en-us/products",
                params={"sort": "price_asc", "limit": "1", "cursor": cursor},
            )
    finally:
        app.dependency_overrides.clear()

    assert first_response.status_code == 200
    assert first_response.json()["items"][0]["price"] == "9.99"
    decoded_cursor = decode_cursor(str(first_response.json()["next_cursor"]))
    assert decoded_cursor["kind"] == "product-price-v1"
    assert decoded_cursor["sort"] == "price_asc"
    assert decoded_cursor["price"] == "9.99"
    assert len(str(decoded_cursor["filter_fingerprint"])) == 64
    assert second_response.status_code == 200
    assert second_response.json()["items"][0]["price"] == "19.99"
    assert second_response.json()["next_cursor"] is None


def test_public_products_support_descending_price_sort(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, PublicProductPriceDescendingPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/en-us/products?sort=price_desc&limit=1")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["items"][0]["price"] == "19.99"


def test_public_product_can_be_read_directly_by_slug(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, PublicProductSlugReadPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/ru-ru/products/by-slug/mediterranean-bowl")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["id"] == str(PRODUCT_ID)
    assert response.json()["title"] == "Mediterranean Bowl RU"
    assert response.json()["ingredients"] == []
    assert response.json()["calories_kcal"] is None


def test_public_product_slug_lookup_returns_not_found(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, PublicProductSlugReadPool(found=False))

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/en-us/products/by-slug/mediterranean-bowl")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json()["detail"] == "Product not found"


def test_public_products_search_by_locale_with_relevance_cursor(monkeypatch: Any) -> None:
    pool = PublicProductSearchPool()
    app = configure_test_app(monkeypatch, pool)
    request_params = {
        "category_id": str(CATEGORY_ID),
        "search": "  Mediterranean   Bow  ",
        "limit": "1",
    }

    try:
        with TestClient(app) as client:
            first_response = client.get("/api/v1/en-us/products", params=request_params)
            cursor = first_response.json()["next_cursor"]
            second_response = client.get(
                "/api/v1/en-us/products",
                params={**request_params, "cursor": cursor},
            )
            mismatched_response = client.get(
                "/api/v1/en-us/products",
                params={**request_params, "search": "Fresh Bowl", "cursor": cursor},
            )
    finally:
        app.dependency_overrides.clear()

    assert first_response.status_code == 200
    first_payload = first_response.json()
    assert first_payload["items"][0]["title"] == "Mediterranean Bowl"
    decoded_cursor = decode_cursor(str(first_payload["next_cursor"]))
    assert decoded_cursor["kind"] == "product-search-v1"
    assert decoded_cursor["exact_title_rank"] == 1
    assert decoded_cursor["title_match_rank"] == 1
    assert decoded_cursor["search_rank"] == "0.765432"
    assert len(str(decoded_cursor["filter_fingerprint"])) == 64

    assert second_response.status_code == 200
    assert second_response.json()["items"][0]["title"] == "Fresh Bowl"
    assert second_response.json()["next_cursor"] is None
    assert mismatched_response.status_code == 422
    assert mismatched_response.json()["detail"] == "Invalid cursor"
    assert pool.call_count == 2


@pytest.mark.parametrize(
    ("locale", "configuration", "vector_column", "title_key"),
    [
        ("hy-am", "pg_catalog.armenian", "search_vector_hy_am", "HY-AM"),
        ("en-us", "pg_catalog.english", "search_vector_en_us", "EN-US"),
        ("ru-ru", "pg_catalog.russian", "search_vector_ru_ru", "RU-RU"),
    ],
)
def test_public_products_search_uses_requested_language(
    monkeypatch: Any,
    locale: str,
    configuration: str,
    vector_column: str,
    title_key: str,
) -> None:
    pool = PublicProductLanguageSearchPool(configuration, vector_column, title_key)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/{locale}/products?search=meal&limit=1")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"items": [], "limit": 1, "next_cursor": None}


@pytest.mark.parametrize("search", ["   ", "x" * 101])
def test_public_products_reject_invalid_search(monkeypatch: Any, search: str) -> None:
    app = configure_test_app(monkeypatch, UnexpectedFetchPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/en-us/products", params={"search": search})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_public_subscriptions_use_cursor_pagination(monkeypatch: Any) -> None:
    pool = PublicSubscriptionListPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/en-us/subscriptions?is_popular=true&limit=1")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["limit"] == 1
    assert payload["items"][0]["slug"] == "protein-pack"
    assert payload["items"][0]["name"] == "Protein Pack"
    assert payload["items"][0]["additional_info"] == ["45g+ protein per meal"]
    assert payload["items"][0]["tagline"] == "Engineered for peak performance"
    assert payload["items"][0]["highlights"] == ["42g+ protein"]
    assert payload["items"][0]["perks"] == ["Free delivery", "Cancel or pause anytime"]
    assert payload["items"][0]["badge"] == "best_value"
    assert payload["items"][0]["image_url"] == (
        "https://cdn.example.test/subscription-plans/images/protein-pack.webp"
    )
    assert payload["items"][0]["sample_meals"] == [
        {
            "id": str(NEXT_PRODUCT_ID),
            "slug": None,
            "title": "Chicken Bowl",
            "image_url": None,
            "price": "10.50",
        },
        {
            "id": str(PRODUCT_ID),
            "slug": "mediterranean-bowl",
            "title": "Mediterranean Bowl",
            "image_url": "https://cdn.example.test/mediterranean-bowl.jpg",
            "price": "12.99",
        },
    ]
    assert payload["items"][0]["daily_schedule"] == [
        {
            "time": "08:00",
            "label": "Breakfast",
            "meal_name": "Protein oats",
            "calories_kcal": 420,
        },
        {"time": "11:00", "label": "Snack", "meal_name": "Greek yogurt", "calories_kcal": None},
        {"time": "13:30", "label": "Lunch", "meal_name": None, "calories_kcal": 650},
    ]
    assert payload["items"][0]["daily_calories_total"] == 1070
    # One batched lookup for the returned page only, not one query per plan.
    assert pool.sample_meal_lookups == [([SUBSCRIPTION_PLAN_ID],)]
    assert decode_cursor(str(payload["next_cursor"])) == {
        "sort_order": 20,
        "price": "129.00",
        "slug": "protein-pack",
        "id": str(SUBSCRIPTION_PLAN_ID),
    }


def test_public_subscription_read_includes_localized_details(monkeypatch: Any) -> None:
    pool = PublicSubscriptionReadPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/hy-am/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["tagline"] == "Engineered for peak performance HY"
    assert payload["highlights"] == ["42g+ protein HY"]
    assert payload["perks"] == []
    assert payload["badge"] == "best_value"
    assert payload["sample_meals"] == [
        {
            "id": str(PRODUCT_ID),
            "slug": "mediterranean-bowl",
            "title": "Mediterranean Bowl HY",
            "image_url": "https://cdn.example.test/mediterranean-bowl.jpg",
            "price": "12.99",
        }
    ]
    # meal_name falls back to null when it has no value in the requested language.
    assert payload["daily_schedule"] == [
        {
            "time": "08:00",
            "label": "Breakfast HY",
            "meal_name": "Protein oats HY",
            "calories_kcal": 420,
        },
        {"time": "11:00", "label": "Snack HY", "meal_name": None, "calories_kcal": None},
        {"time": "13:30", "label": "Lunch HY", "meal_name": None, "calories_kcal": 650},
    ]
    assert payload["daily_calories_total"] == 1070
    assert pool.sample_meal_lookups == [([SUBSCRIPTION_PLAN_ID],)]


@pytest.mark.parametrize(
    ("daily_schedule", "expected_daily_schedule"),
    [
        pytest.param([], [], id="empty-schedule"),
        pytest.param(
            [
                {"time": "08:00", "label": localized_text("Breakfast")},
                {
                    "time": "13:00",
                    "label": localized_text("Lunch"),
                    "meal_name": {"RU-RU": "Lunch bowl RU"},
                },
            ],
            [
                {
                    "time": "08:00",
                    "label": "Breakfast RU",
                    "meal_name": None,
                    "calories_kcal": None,
                },
                {
                    "time": "13:00",
                    "label": "Lunch RU",
                    "meal_name": "Lunch bowl RU",
                    "calories_kcal": None,
                },
            ],
            id="schedule-without-calories",
        ),
    ],
)
def test_public_subscription_daily_calories_total_is_null_without_calories(
    monkeypatch: Any,
    daily_schedule: list[dict[str, object]],
    expected_daily_schedule: list[dict[str, object]],
) -> None:
    app = configure_test_app(monkeypatch, PublicSubscriptionReadPool(daily_schedule=daily_schedule))

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/ru-ru/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["daily_schedule"] == expected_daily_schedule
    assert response.json()["daily_calories_total"] is None


def test_public_subscription_daily_calories_total_counts_zero_calories(monkeypatch: Any) -> None:
    daily_schedule: list[dict[str, object]] = [
        {"time": "07:00", "label": localized_text("Water"), "calories_kcal": 0},
        {"time": "08:00", "label": localized_text("Breakfast")},
    ]
    app = configure_test_app(monkeypatch, PublicSubscriptionReadPool(daily_schedule=daily_schedule))

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/en-us/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["daily_calories_total"] == 0


def test_public_subscription_read_requires_active_plan(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, PublicSubscriptionReadNotFoundPool())

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/en-us/subscriptions/{SUBSCRIPTION_PLAN_ID}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json()["detail"] == "Subscription plan not found"


def test_public_routes_reject_unsupported_locale(monkeypatch: Any) -> None:
    app = configure_test_app(monkeypatch, UnexpectedFetchPool())

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/es-es/categories")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["detail"] == "Unsupported locale"
