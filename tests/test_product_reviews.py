import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from backend.apps.accounts.auth import UserIdentity, get_current_user
from backend.apps.admin import auth as admin_auth_module
from backend.apps.common.enums import LanguageCode
from backend.apps.common.pagination import decode_cursor, encode_cursor
from backend.apps.reviews.service import review_author_name
from backend.config.database import get_pool
from fastapi.testclient import TestClient

USER_ID = UUID("50000000-0000-0000-0000-000000000001")
OTHER_USER_ID = UUID("50000000-0000-0000-0000-000000000002")
ADMIN_ID = UUID("40000000-0000-0000-0000-000000000001")
PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000001")
NEXT_PRODUCT_ID = UUID("10000000-0000-0000-0000-000000000002")
CATEGORY_ID = UUID("00000000-0000-0000-0000-000000000001")
REVIEW_ID = UUID("60000000-0000-0000-0000-000000000001")
NEXT_REVIEW_ID = UUID("60000000-0000-0000-0000-000000000002")
LAST_REVIEW_ID = UUID("60000000-0000-0000-0000-000000000003")
NOW = datetime(2026, 1, 1, tzinfo=UTC)

REVIEWS_URL = f"/api/v1/en-us/products/{PRODUCT_ID}/reviews"
MY_REVIEW_URL = f"{REVIEWS_URL}/me"
ADMIN_REVIEWS_URL = "/api/v1/admin/reviews"


class DummyPool:
    async def close(self) -> None:
        return None


async def create_dummy_pool() -> DummyPool:
    return DummyPool()


def current_user() -> UserIdentity:
    return UserIdentity(
        id=USER_ID,
        firebase_uid="firebase-user-uid",
        first_name="Anna",
        last_name="Karapetyan",
        email="anna@example.com",
        registration_provider="password",
        sign_in_provider="password",
        roles=frozenset(),
        created_at=NOW,
        updated_at=NOW,
    )


def configure_test_app(
    monkeypatch: Any,
    pool: object,
    *,
    authenticated: bool = True,
    admin: bool = False,
) -> Any:
    from backend.config import database
    from backend.config.asgi import app

    monkeypatch.setattr(database, "create_pool", create_dummy_pool)
    app.dependency_overrides[get_pool] = lambda: pool
    if authenticated:
        app.dependency_overrides[get_current_user] = current_user
    if admin:
        app.dependency_overrides[admin_auth_module.admin_auth] = lambda: (
            admin_auth_module.AdminUser(
                id=ADMIN_ID,
                username="admin@mail.com",
                token_version=1,
            )
        )
    return app


def review_record(
    *,
    review_id: UUID = REVIEW_ID,
    user_id: UUID = USER_ID,
    first_name: str | None = "Anna",
    last_name: str | None = "Karapetyan",
    rating: int = 5,
    comment: str | None = "Fresh and filling.",
    status: str = "published",
    created_at: datetime = NOW,
) -> dict[str, object]:
    return {
        "id": review_id,
        "product_id": PRODUCT_ID,
        "user_id": user_id,
        "rating": rating,
        "comment": comment,
        "status": status,
        "created_at": created_at,
        "updated_at": created_at,
        "author_first_name": first_name,
        "author_last_name": last_name,
    }


def admin_review_record(**kwargs: Any) -> dict[str, object]:
    return {
        **review_record(**kwargs),
        "author_email": "anna@example.com",
        "product_slug": "mediterranean-bowl",
        "product_title": json.dumps(
            {
                "HY-AM": "Միջերկրածովյան բոուլ",
                "EN-US": "Mediterranean Bowl",
                "RU-RU": "Средиземноморский боул",
            }
        ),
    }


class ReviewPool:
    """Answers the review queries from in-memory state and records every call."""

    def __init__(
        self,
        *,
        product_exists: bool = True,
        can_review: bool = True,
        public_pages: list[list[dict[str, object]]] | None = None,
        own_review: dict[str, object] | None = None,
        existing_status: str = "published",
        delete_count: int = 1,
        admin_rows: list[dict[str, object]] | None = None,
        admin_total: int = 0,
        updated_review: dict[str, object] | None = None,
    ) -> None:
        self.product_exists = product_exists
        self.can_review = can_review
        self.public_pages = list(public_pages or [])
        self.own_review = own_review
        self.existing_status = existing_status
        self.delete_count = delete_count
        self.admin_rows = admin_rows or []
        self.admin_total = admin_total
        self.updated_review = updated_review
        self.calls: list[tuple[str, str, tuple[object, ...]]] = []

    def queries(self, needle: str) -> list[tuple[str, tuple[object, ...]]]:
        return [(query, args) for _, query, args in self.calls if needle in query]

    async def fetchval(self, query: str, *args: object) -> object:
        self.calls.append(("fetchval", query, args))
        assert "SELECT EXISTS (SELECT 1 FROM products WHERE id = $1)" in query
        assert args == (PRODUCT_ID,)
        return self.product_exists

    async def fetchrow(self, query: str, *args: object) -> dict[str, object] | None:
        self.calls.append(("fetchrow", query, args))
        if "AS can_review" in query:
            return {"product_exists": self.product_exists, "can_review": self.can_review}
        if "INSERT INTO product_reviews" in query:
            product_id, user_id, rating, comment = args
            assert (product_id, user_id) == (PRODUCT_ID, USER_ID)
            return review_record(
                rating=int(str(rating)),
                comment=comment if comment is None else str(comment),
                status=self.existing_status,
            )
        if "UPDATE product_reviews" in query:
            return self.updated_review
        if "SELECT count(*) AS total FROM product_reviews" in query:
            return {"total": self.admin_total}
        if "r.user_id = $2" in query:
            assert args == (PRODUCT_ID, USER_ID)
            return self.own_review
        raise AssertionError(f"Unexpected fetchrow: {query}")

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        self.calls.append(("fetch", query, args))
        if "FROM product_reviews AS r" in query and "INNER JOIN products AS p" in query:
            return self.admin_rows
        if "FROM product_reviews AS r" in query:
            return self.public_pages.pop(0) if self.public_pages else []
        raise AssertionError(f"Unexpected fetch: {query}")

    async def execute(self, query: str, *args: object) -> str:
        self.calls.append(("execute", query, args))
        assert "DELETE FROM product_reviews" in query
        return f"DELETE {self.delete_count}"


# --- author names -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first_name", "last_name", "language", "expected"),
    [
        ("Anna", "Karapetyan", LanguageCode.EN_US, "Anna K."),
        ("  Anna ", " karapetyan", LanguageCode.EN_US, "Anna K."),
        ("Анна", "иванова", LanguageCode.RU_RU, "Анна И."),
        ("Anna", None, LanguageCode.EN_US, "Anna"),
        ("Anna", "   ", LanguageCode.EN_US, "Anna"),
        (None, "Karapetyan", LanguageCode.EN_US, "Customer"),
        (None, None, LanguageCode.RU_RU, "Покупатель"),
        ("", "", LanguageCode.HY_AM, "Հաճախորդ"),
    ],
)
def test_review_author_name_uses_first_name_and_last_initial(
    first_name: str | None,
    last_name: str | None,
    language: LanguageCode,
    expected: str,
) -> None:
    assert review_author_name(first_name, last_name, language) == expected


# --- public list ----------------------------------------------------------------------------


def test_public_reviews_list_published_reviews_with_cursor_pagination(monkeypatch: Any) -> None:
    first = review_record()
    second = review_record(
        review_id=NEXT_REVIEW_ID,
        user_id=OTHER_USER_ID,
        first_name="Davit",
        last_name=None,
        rating=4,
        comment=None,
        created_at=NOW - timedelta(days=1),
    )
    third = review_record(
        review_id=LAST_REVIEW_ID,
        first_name=None,
        last_name=None,
        rating=3,
        created_at=NOW - timedelta(days=2),
    )
    pool = ReviewPool(public_pages=[[first, second, third], [third]])
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            first_page = client.get(f"{REVIEWS_URL}?limit=2")
            next_cursor = first_page.json()["next_cursor"]
            second_page = client.get(
                f"/api/v1/ru-ru/products/{PRODUCT_ID}/reviews",
                params={"limit": 2, "cursor": next_cursor},
            )
    finally:
        app.dependency_overrides.clear()

    assert first_page.status_code == 200
    payload = first_page.json()
    assert payload["limit"] == 2
    assert payload["items"] == [
        {
            "id": str(REVIEW_ID),
            "rating": 5,
            "comment": "Fresh and filling.",
            "author_name": "Anna K.",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        },
        {
            "id": str(NEXT_REVIEW_ID),
            "rating": 4,
            "comment": None,
            "author_name": "Davit",
            "created_at": "2025-12-31T00:00:00Z",
            "updated_at": "2025-12-31T00:00:00Z",
        },
    ]
    assert decode_cursor(str(next_cursor)) == {
        "created_at": "2025-12-31T00:00:00+00:00",
        "id": str(NEXT_REVIEW_ID),
    }

    assert second_page.status_code == 200
    assert second_page.json()["next_cursor"] is None
    assert [item["author_name"] for item in second_page.json()["items"]] == ["Покупатель"]

    list_queries = pool.queries("FROM product_reviews AS r")
    assert len(list_queries) == 2
    first_query, first_args = list_queries[0]
    # Hidden reviews never reach the public list; no email or user id is selected for it.
    assert "r.status = $2" in first_query
    assert "ORDER BY r.created_at DESC, r.id DESC" in first_query
    assert "u.email" not in first_query
    assert first_args == (PRODUCT_ID, "published", 3)
    second_query, second_args = list_queries[1]
    assert "(r.created_at, r.id) < ($3, $4)" in second_query
    assert second_args == (
        PRODUCT_ID,
        "published",
        NOW - timedelta(days=1),
        NEXT_REVIEW_ID,
        3,
    )
    # A non-empty page proves the product exists: no extra lookup.
    assert pool.queries("SELECT EXISTS") == []


def test_public_reviews_never_expose_reviewer_identity(monkeypatch: Any) -> None:
    pool = ReviewPool(public_pages=[[review_record()]])
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get(REVIEWS_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert set(item) == {"id", "rating", "comment", "author_name", "created_at", "updated_at"}
    assert "anna@example.com" not in response.text
    assert str(USER_ID) not in response.text
    assert "Karapetyan" not in response.text


def test_public_reviews_of_existing_product_without_reviews_are_empty(monkeypatch: Any) -> None:
    pool = ReviewPool(public_pages=[[]])
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get(REVIEWS_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"items": [], "limit": 20, "next_cursor": None}
    assert len(pool.queries("SELECT EXISTS")) == 1


def test_public_reviews_of_unknown_product_return_not_found(monkeypatch: Any) -> None:
    pool = ReviewPool(product_exists=False, public_pages=[[]])
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get(REVIEWS_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor",
        encode_cursor({"created_at": "2026-01-01T00:00:00", "id": str(REVIEW_ID)}),
        encode_cursor({"created_at": "2026-01-01T00:00:00+00:00"}),
    ],
)
def test_public_reviews_reject_invalid_cursor(monkeypatch: Any, cursor: str) -> None:
    pool = ReviewPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get(REVIEWS_URL, params={"cursor": cursor})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert pool.calls == []


def test_public_reviews_reject_unsupported_locale(monkeypatch: Any) -> None:
    pool = ReviewPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/de-de/products/{PRODUCT_ID}/reviews")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert pool.calls == []


def test_product_by_slug_route_still_wins_over_reviews(monkeypatch: Any) -> None:
    class SlugPool:
        async def fetchrow(self, query: str, *args: object) -> None:
            assert "WHERE p.slug = $1" in query
            assert args == ("reviews",)
            return None

    app = configure_test_app(monkeypatch, SlugPool(), authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/en-us/products/by-slug/reviews")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}


# --- current user's review ------------------------------------------------------------------


def test_review_requires_a_delivered_order_with_the_product(monkeypatch: Any) -> None:
    pool = ReviewPool(can_review=False)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(MY_REVIEW_URL, json={"rating": 5, "comment": "Great"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403
    assert response.json() == {
        "detail": {
            "code": "review_not_eligible",
            "message": (
                "Only customers with a delivered order containing this product can review it"
            ),
        }
    }
    eligibility_query, eligibility_args = pool.queries("AS can_review")[0]
    assert "INNER JOIN order_items AS oi ON oi.order_id = o.id" in eligibility_query
    assert "o.user_id = $2" in eligibility_query
    assert "o.status = $3" in eligibility_query
    assert "oi.product_id = $1" in eligibility_query
    assert eligibility_args == (PRODUCT_ID, USER_ID, "delivered")
    assert pool.queries("INSERT INTO product_reviews") == []


def test_eligible_customer_creates_review(monkeypatch: Any) -> None:
    pool = ReviewPool(can_review=True)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(
                MY_REVIEW_URL, json={"rating": 4, "comment": "  Tasty and fresh.  "}
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "id": str(REVIEW_ID),
        "rating": 4,
        "comment": "Tasty and fresh.",
        "author_name": "Anna K.",
        "status": "published",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    upsert_query, upsert_args = pool.queries("INSERT INTO product_reviews")[0]
    assert "ON CONFLICT (product_id, user_id) DO UPDATE" in upsert_query
    assert upsert_args == (PRODUCT_ID, USER_ID, 4, "Tasty and fresh.")


def test_updating_review_replaces_rating_and_keeps_hidden_status(monkeypatch: Any) -> None:
    pool = ReviewPool(can_review=True, existing_status="hidden")
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(MY_REVIEW_URL, json={"rating": 2, "comment": "   "})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["rating"] == 2
    assert response.json()["comment"] is None
    assert response.json()["status"] == "hidden"
    upsert_query, upsert_args = pool.queries("INSERT INTO product_reviews")[0]
    update_clause = upsert_query.split("DO UPDATE", 1)[1].split("RETURNING", 1)[0]
    assert "rating = EXCLUDED.rating" in update_clause
    assert "comment = EXCLUDED.comment" in update_clause
    assert "status" not in update_clause
    assert upsert_args == (PRODUCT_ID, USER_ID, 2, None)


def test_review_upsert_for_unknown_product_returns_not_found(monkeypatch: Any) -> None:
    pool = ReviewPool(product_exists=False, can_review=False)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(MY_REVIEW_URL, json={"rating": 5})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}
    assert pool.queries("INSERT INTO product_reviews") == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"rating": 0},
        {"rating": 6},
        {"rating": "five"},
        {"rating": 5, "comment": "x" * 2001},
        {"rating": 5, "status": "published"},
    ],
)
def test_review_upsert_validates_payload(monkeypatch: Any, payload: dict[str, object]) -> None:
    pool = ReviewPool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.put(MY_REVIEW_URL, json=payload)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert pool.calls == []


def test_my_review_returns_review_and_eligibility(monkeypatch: Any) -> None:
    pool = ReviewPool(can_review=True, own_review=review_record(status="hidden"))
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get(MY_REVIEW_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "can_review": True,
        "review": {
            "id": str(REVIEW_ID),
            "rating": 5,
            "comment": "Fresh and filling.",
            "author_name": "Anna K.",
            "status": "hidden",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        },
    }


def test_my_review_is_null_when_user_has_not_reviewed(monkeypatch: Any) -> None:
    pool = ReviewPool(can_review=False, own_review=None)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get(MY_REVIEW_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"can_review": False, "review": None}


def test_my_review_of_unknown_product_returns_not_found(monkeypatch: Any) -> None:
    pool = ReviewPool(product_exists=False)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.get(MY_REVIEW_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}


def test_delete_my_review(monkeypatch: Any) -> None:
    pool = ReviewPool(delete_count=1)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.delete(MY_REVIEW_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 204
    delete_query, delete_args = pool.queries("DELETE FROM product_reviews")[0]
    assert "WHERE product_id = $1 AND user_id = $2" in delete_query
    assert delete_args == (PRODUCT_ID, USER_ID)


def test_delete_missing_review_returns_not_found(monkeypatch: Any) -> None:
    pool = ReviewPool(delete_count=0)
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            response = client.delete(MY_REVIEW_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Review not found"}


@pytest.mark.parametrize(
    ("method", "body"),
    [("GET", None), ("PUT", {"rating": 5}), ("DELETE", None)],
)
def test_my_review_routes_require_authentication(
    monkeypatch: Any,
    method: str,
    body: dict[str, object] | None,
) -> None:
    pool = ReviewPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.request(method, MY_REVIEW_URL, json=body)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert pool.calls == []


# --- rating aggregates on products ----------------------------------------------------------


def product_record(
    *,
    product_id: UUID = PRODUCT_ID,
    rating_average: Decimal | None = Decimal("4.8"),
    review_count: int = 312,
) -> dict[str, object]:
    localized = {"HY-AM": "Բոուլ", "EN-US": "Bowl", "RU-RU": "Боул"}
    return {
        "id": product_id,
        "slug": f"bowl-{product_id.int}",
        "title": json.dumps(localized),
        "description": json.dumps(localized),
        "images": json.dumps([{"url": "https://cdn.example.test/bowl.jpg"}]),
        "image_tags": json.dumps({}),
        "text_tags": json.dumps({}),
        "serving_size": json.dumps({}),
        "readiness_time_minutes": 3,
        "price": Decimal("12.99"),
        "allergens": json.dumps({}),
        "allergen_information": json.dumps({}),
        "storage_delivery": json.dumps({}),
        "created_at": NOW,
        "updated_at": NOW,
        "category_ids": [CATEGORY_ID],
        "rating_average": rating_average,
        "review_count": review_count,
    }


UNRATED_PRODUCT = product_record(product_id=NEXT_PRODUCT_ID, rating_average=None, review_count=0)


class ProductAggregatePool:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        self.queries.append(query)
        extra: dict[str, object] = {}
        if "FROM user_cart_items AS ci" in query:
            extra = {"quantity": 1}
        elif "FROM user_favorite_products AS uf" in query:
            extra = {"favorited_at": NOW}
        else:
            assert "FROM products AS p" in query
        return [{**product_record(), **extra}, {**UNRATED_PRODUCT, **extra}]

    async def fetchrow(self, query: str, *args: object) -> dict[str, object]:
        self.queries.append(query)
        assert "FROM products AS p" in query
        return product_record()


def assert_rating_aggregates_in_query(query: str) -> None:
    assert "round(avg(review.rating)::numeric, 1)" in query
    assert "AS rating_average" in query
    assert "AS review_count" in query
    assert query.count("review.status = 'published'") == 2


def test_public_products_include_rating_aggregates_in_a_single_query(monkeypatch: Any) -> None:
    pool = ProductAggregatePool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            listed = client.get("/api/v1/en-us/products?limit=2")
            list_queries = list(pool.queries)
            by_id = client.get(f"/api/v1/en-us/products/{PRODUCT_ID}")
            by_slug = client.get("/api/v1/en-us/products/by-slug/mediterranean-bowl")
    finally:
        app.dependency_overrides.clear()

    assert listed.status_code == 200
    rated, unrated = listed.json()["items"]
    assert rated["rating_average"] == 4.8
    assert rated["review_count"] == 312
    assert unrated["rating_average"] is None
    assert unrated["review_count"] == 0
    # Aggregated with correlated subqueries in the product query: one query per page, no N+1.
    assert len(list_queries) == 1
    assert_rating_aggregates_in_query(list_queries[0])

    for response in (by_id, by_slug):
        assert response.status_code == 200
        assert response.json()["rating_average"] == 4.8
        assert response.json()["review_count"] == 312


def test_cart_and_favorites_include_rating_aggregates(monkeypatch: Any) -> None:
    pool = ProductAggregatePool()
    app = configure_test_app(monkeypatch, pool)

    try:
        with TestClient(app) as client:
            cart = client.get("/api/v1/en-us/cart")
            favorites = client.get("/api/v1/en-us/favorites?limit=5")
    finally:
        app.dependency_overrides.clear()

    assert cart.status_code == 200
    cart_products = [item["product"] for item in cart.json()["items"]]
    assert [(p["rating_average"], p["review_count"]) for p in cart_products] == [
        (4.8, 312),
        (None, 0),
    ]
    assert favorites.status_code == 200
    assert [(p["rating_average"], p["review_count"]) for p in favorites.json()["items"]] == [
        (4.8, 312),
        (None, 0),
    ]
    assert len(pool.queries) == 2
    for query in pool.queries:
        assert_rating_aggregates_in_query(query)


# --- admin moderation -----------------------------------------------------------------------


def test_admin_lists_reviews_with_filters(monkeypatch: Any) -> None:
    pool = ReviewPool(admin_rows=[admin_review_record(status="hidden", rating=2)], admin_total=51)
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin=True)

    try:
        with TestClient(app) as client:
            response = client.get(
                ADMIN_REVIEWS_URL,
                params={
                    "product_id": str(PRODUCT_ID),
                    "status": "hidden",
                    "rating": 2,
                    "page": 2,
                    "limit": 50,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": str(REVIEW_ID),
                "rating": 2,
                "comment": "Fresh and filling.",
                "status": "hidden",
                "author_name": "Anna K.",
                "product": {
                    "id": str(PRODUCT_ID),
                    "slug": "mediterranean-bowl",
                    "title": {
                        "HY-AM": "Միջերկրածովյան բոուլ",
                        "EN-US": "Mediterranean Bowl",
                        "RU-RU": "Средиземноморский боул",
                    },
                },
                "reviewer": {
                    "id": str(USER_ID),
                    "first_name": "Anna",
                    "last_name": "Karapetyan",
                    "email": "anna@example.com",
                },
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            }
        ],
        "total": 51,
        "page": 2,
        "limit": 50,
        "total_pages": 2,
    }
    count_query, count_args = pool.queries("SELECT count(*) AS total FROM product_reviews")[0]
    assert "r.product_id = $1 AND r.status = $2 AND r.rating = $3" in count_query
    assert count_args == (PRODUCT_ID, "hidden", 2)
    list_query, list_args = pool.queries("INNER JOIN products AS p")[0]
    assert "r.product_id = $1 AND r.status = $2 AND r.rating = $3" in list_query
    assert "ORDER BY r.created_at DESC, r.id DESC" in list_query
    assert "LIMIT $4" in list_query
    assert "OFFSET $5" in list_query
    assert list_args == (PRODUCT_ID, "hidden", 2, 50, 50)


def test_admin_lists_reviews_without_filters(monkeypatch: Any) -> None:
    pool = ReviewPool(admin_rows=[], admin_total=0)
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin=True)

    try:
        with TestClient(app) as client:
            response = client.get(ADMIN_REVIEWS_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "total": 0,
        "page": 1,
        "limit": 100,
        "total_pages": 0,
    }
    count_query, count_args = pool.queries("SELECT count(*) AS total FROM product_reviews")[0]
    assert "WHERE" not in count_query
    assert count_args == ()
    assert pool.queries("INNER JOIN products AS p")[0][1] == (100, 0)


@pytest.mark.parametrize("params", [{"status": "deleted"}, {"rating": 0}, {"rating": 6}])
def test_admin_review_list_rejects_invalid_filters(
    monkeypatch: Any,
    params: dict[str, object],
) -> None:
    pool = ReviewPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin=True)

    try:
        with TestClient(app) as client:
            response = client.get(ADMIN_REVIEWS_URL, params=params)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert pool.calls == []


def test_admin_hides_review(monkeypatch: Any) -> None:
    pool = ReviewPool(updated_review=admin_review_record(status="hidden"))
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin=True)

    try:
        with TestClient(app) as client:
            response = client.patch(f"{ADMIN_REVIEWS_URL}/{REVIEW_ID}", json={"status": "hidden"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == "hidden"
    assert response.json()["reviewer"]["email"] == "anna@example.com"
    update_query, update_args = pool.queries("UPDATE product_reviews")[0]
    assert "SET status = $2" in update_query
    assert update_args == (REVIEW_ID, "hidden")


def test_admin_status_change_of_missing_review_returns_not_found(monkeypatch: Any) -> None:
    pool = ReviewPool(updated_review=None)
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin=True)

    try:
        with TestClient(app) as client:
            missing = client.patch(f"{ADMIN_REVIEWS_URL}/{REVIEW_ID}", json={"status": "published"})
            invalid = client.patch(f"{ADMIN_REVIEWS_URL}/{REVIEW_ID}", json={"status": "spam"})
    finally:
        app.dependency_overrides.clear()

    assert missing.status_code == 404
    assert missing.json() == {"detail": "Review not found"}
    assert invalid.status_code == 422


def test_admin_deletes_review(monkeypatch: Any) -> None:
    pool = ReviewPool(delete_count=1)
    app = configure_test_app(monkeypatch, pool, authenticated=False, admin=True)

    try:
        with TestClient(app) as client:
            deleted = client.delete(f"{ADMIN_REVIEWS_URL}/{REVIEW_ID}")
            pool.delete_count = 0
            missing = client.delete(f"{ADMIN_REVIEWS_URL}/{REVIEW_ID}")
    finally:
        app.dependency_overrides.clear()

    assert deleted.status_code == 204
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Review not found"}
    delete_query, delete_args = pool.queries("DELETE FROM product_reviews")[0]
    assert "WHERE id = $1" in delete_query
    assert delete_args == (REVIEW_ID,)


def test_admin_review_routes_require_admin_authentication(monkeypatch: Any) -> None:
    pool = ReviewPool()
    app = configure_test_app(monkeypatch, pool, authenticated=False)

    try:
        with TestClient(app) as client:
            response = client.get(ADMIN_REVIEWS_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert pool.calls == []
