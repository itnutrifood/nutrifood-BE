from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import cast
from uuid import UUID

import asyncpg

from backend.apps.common.db import json_object, rows_affected
from backend.apps.common.enums import OrderStatus
from backend.apps.products.exceptions import ProductNotFoundError
from backend.apps.products.schemas import LocalizedText
from backend.apps.reviews.enums import ReviewStatus
from backend.apps.reviews.schemas import (
    AdminProductReviewRecord,
    ProductReviewEligibility,
    ProductReviewRecord,
)

REVIEW_COLUMNS = """
    r.id,
    r.product_id,
    r.user_id,
    r.rating,
    r.comment,
    r.status,
    r.created_at,
    r.updated_at,
    u.first_name AS author_first_name,
    u.last_name AS author_last_name
"""

ADMIN_REVIEW_COLUMNS = f"""
    {REVIEW_COLUMNS},
    u.email AS author_email,
    p.slug AS product_slug,
    p.title AS product_title
"""


def review_from_record(record: Mapping[str, object]) -> ProductReviewRecord:
    return ProductReviewRecord(
        id=cast(UUID, record["id"]),
        product_id=cast(UUID, record["product_id"]),
        user_id=cast(UUID, record["user_id"]),
        rating=cast(int, record["rating"]),
        comment=cast(str | None, record["comment"]),
        status=ReviewStatus(cast(str, record["status"])),
        author_first_name=cast(str | None, record["author_first_name"]),
        author_last_name=cast(str | None, record["author_last_name"]),
        created_at=cast(datetime, record["created_at"]),
        updated_at=cast(datetime, record["updated_at"]),
    )


def admin_review_from_record(record: Mapping[str, object]) -> AdminProductReviewRecord:
    return AdminProductReviewRecord(
        **review_from_record(record).model_dump(),
        author_email=cast(str, record["author_email"]),
        product_slug=cast(str | None, record["product_slug"]),
        product_title=LocalizedText.model_validate(json_object(record["product_title"])),
    )


async def product_exists(pool: asyncpg.Pool, product_id: UUID) -> bool:
    exists = await pool.fetchval(
        "SELECT EXISTS (SELECT 1 FROM products WHERE id = $1)",
        product_id,
    )
    return exists is True


async def get_review_eligibility(
    pool: asyncpg.Pool,
    product_id: UUID,
    user_id: UUID,
) -> ProductReviewEligibility:
    """Whether the product exists and the user has a delivered order containing it."""
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            """
            SELECT
                EXISTS (SELECT 1 FROM products WHERE id = $1) AS product_exists,
                EXISTS (
                    SELECT 1
                    FROM orders AS o
                    INNER JOIN order_items AS oi ON oi.order_id = o.id
                    WHERE o.user_id = $2
                        AND o.status = $3
                        AND oi.product_id = $1
                ) AS can_review
            """,
            product_id,
            user_id,
            OrderStatus.DELIVERED.value,
        ),
    )
    if row is None:
        return ProductReviewEligibility(product_exists=False, can_review=False)
    return ProductReviewEligibility(
        product_exists=row["product_exists"] is True,
        can_review=row["can_review"] is True,
    )


async def list_published_reviews(
    pool: asyncpg.Pool,
    product_id: UUID,
    limit: int,
    cursor: tuple[datetime, UUID] | None,
) -> list[ProductReviewRecord]:
    """Return up to limit + 1 published reviews, newest first, after the cursor."""
    params: list[object] = [product_id, ReviewStatus.PUBLISHED.value]
    cursor_condition = ""

    if cursor is not None:
        params.extend(cursor)
        cursor_condition = "AND (r.created_at, r.id) < ($3, $4)"

    params.append(limit + 1)
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {REVIEW_COLUMNS}
            FROM product_reviews AS r
            INNER JOIN users AS u ON u.id = r.user_id
            WHERE r.product_id = $1
                AND r.status = $2
                {cursor_condition}
            ORDER BY r.created_at DESC, r.id DESC
            LIMIT ${len(params)}
            """,
            *params,
        ),
    )
    return [review_from_record(row) for row in rows]


async def get_user_review(
    pool: asyncpg.Pool,
    product_id: UUID,
    user_id: UUID,
) -> ProductReviewRecord | None:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {REVIEW_COLUMNS}
            FROM product_reviews AS r
            INNER JOIN users AS u ON u.id = r.user_id
            WHERE r.product_id = $1
                AND r.user_id = $2
            """,
            product_id,
            user_id,
        ),
    )
    return review_from_record(row) if row is not None else None


async def upsert_user_review(
    pool: asyncpg.Pool,
    product_id: UUID,
    user_id: UUID,
    rating: int,
    comment: str | None,
) -> ProductReviewRecord:
    """Create the user's review or replace its rating and comment.

    The status is left untouched on update, so a hidden review stays hidden.
    """
    try:
        row = cast(
            Mapping[str, object] | None,
            await pool.fetchrow(
                f"""
                WITH r AS (
                    INSERT INTO product_reviews (product_id, user_id, rating, comment)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (product_id, user_id) DO UPDATE
                    SET rating = EXCLUDED.rating,
                        comment = EXCLUDED.comment
                    RETURNING *
                )
                SELECT {REVIEW_COLUMNS}
                FROM r
                INNER JOIN users AS u ON u.id = r.user_id
                """,
                product_id,
                user_id,
                rating,
                comment,
            ),
        )
    except asyncpg.ForeignKeyViolationError as exc:
        # The product was deleted between the eligibility check and the write.
        raise ProductNotFoundError from exc

    if row is None:
        raise RuntimeError("Review upsert did not return a row")
    return review_from_record(row)


async def delete_user_review(pool: asyncpg.Pool, product_id: UUID, user_id: UUID) -> bool:
    command_status = cast(
        str,
        await pool.execute(
            "DELETE FROM product_reviews WHERE product_id = $1 AND user_id = $2",
            product_id,
            user_id,
        ),
    )
    return rows_affected(command_status) > 0


async def list_admin_reviews(
    pool: asyncpg.Pool,
    product_id: UUID | None,
    status: ReviewStatus | None,
    rating: int | None,
    limit: int,
    offset: int,
) -> tuple[list[AdminProductReviewRecord], int]:
    params: list[object] = []
    conditions: list[str] = []

    if product_id is not None:
        params.append(product_id)
        conditions.append(f"r.product_id = ${len(params)}")
    if status is not None:
        params.append(status.value)
        conditions.append(f"r.status = ${len(params)}")
    if rating is not None:
        params.append(rating)
        conditions.append(f"r.rating = ${len(params)}")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    count_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"SELECT count(*) AS total FROM product_reviews AS r {where_clause}",
            *params,
        ),
    )
    total = cast(int, count_row["total"]) if count_row is not None else 0

    params.extend([limit, offset])
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {ADMIN_REVIEW_COLUMNS}
            FROM product_reviews AS r
            INNER JOIN users AS u ON u.id = r.user_id
            INNER JOIN products AS p ON p.id = r.product_id
            {where_clause}
            ORDER BY r.created_at DESC, r.id DESC
            LIMIT ${len(params) - 1}
            OFFSET ${len(params)}
            """,
            *params,
        ),
    )
    return [admin_review_from_record(row) for row in rows], total


async def update_review_status(
    pool: asyncpg.Pool,
    review_id: UUID,
    status: ReviewStatus,
) -> AdminProductReviewRecord | None:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            WITH r AS (
                UPDATE product_reviews
                SET status = $2
                WHERE id = $1
                RETURNING *
            )
            SELECT {ADMIN_REVIEW_COLUMNS}
            FROM r
            INNER JOIN users AS u ON u.id = r.user_id
            INNER JOIN products AS p ON p.id = r.product_id
            """,
            review_id,
            status.value,
        ),
    )
    return admin_review_from_record(row) if row is not None else None


async def delete_review(pool: asyncpg.Pool, review_id: UUID) -> bool:
    command_status = cast(
        str,
        await pool.execute("DELETE FROM product_reviews WHERE id = $1", review_id),
    )
    return rows_affected(command_status) > 0
