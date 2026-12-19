from uuid import UUID

import asyncpg

from backend.apps.common.pagination import page_count, page_offset
from backend.apps.reviews import repository
from backend.apps.reviews.enums import ReviewStatus
from backend.apps.reviews.exceptions import ProductReviewNotFoundError
from backend.apps.reviews.schemas import (
    AdminProductReviewListResponse,
    AdminProductReviewRead,
    AdminProductReviewRecord,
    AdminReviewerRead,
    AdminReviewProductRead,
)
from backend.apps.reviews.service import review_author_name


def to_admin_review(review: AdminProductReviewRecord) -> AdminProductReviewRead:
    return AdminProductReviewRead(
        id=review.id,
        rating=review.rating,
        comment=review.comment,
        status=review.status,
        author_name=review_author_name(review.author_first_name, review.author_last_name),
        product=AdminReviewProductRead(
            id=review.product_id,
            slug=review.product_slug,
            title=review.product_title,
        ),
        reviewer=AdminReviewerRead(
            id=review.user_id,
            first_name=review.author_first_name,
            last_name=review.author_last_name,
            email=review.author_email,
        ),
        created_at=review.created_at,
        updated_at=review.updated_at,
    )


async def list_reviews(
    pool: asyncpg.Pool,
    product_id: UUID | None,
    status: ReviewStatus | None,
    rating: int | None,
    page: int,
    limit: int,
) -> AdminProductReviewListResponse:
    reviews, total = await repository.list_admin_reviews(
        pool,
        product_id,
        status,
        rating,
        limit,
        page_offset(page, limit),
    )
    return AdminProductReviewListResponse(
        items=[to_admin_review(review) for review in reviews],
        total=total,
        page=page,
        limit=limit,
        total_pages=page_count(total, limit),
    )


async def update_review_status(
    pool: asyncpg.Pool,
    review_id: UUID,
    status: ReviewStatus,
) -> AdminProductReviewRead:
    review = await repository.update_review_status(pool, review_id, status)
    if review is None:
        raise ProductReviewNotFoundError
    return to_admin_review(review)


async def delete_review(pool: asyncpg.Pool, review_id: UUID) -> None:
    if not await repository.delete_review(pool, review_id):
        raise ProductReviewNotFoundError
