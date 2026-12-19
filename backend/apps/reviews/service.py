from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg

from backend.apps.common.enums import LanguageCode
from backend.apps.common.exceptions import InvalidCursorError
from backend.apps.common.pagination import CursorPage, decode_cursor, encode_cursor
from backend.apps.products.exceptions import ProductNotFoundError
from backend.apps.reviews import repository
from backend.apps.reviews.exceptions import (
    ProductReviewNotEligibleError,
    ProductReviewNotFoundError,
)
from backend.apps.reviews.schemas import (
    MyProductReviewRead,
    OwnProductReviewRead,
    ProductReviewRecord,
    ProductReviewUpsert,
    PublicProductReviewRead,
)

# Shown instead of a name when the reviewer has not set a first name.
ANONYMOUS_AUTHOR_NAMES: dict[LanguageCode, str] = {
    LanguageCode.HY_AM: "Հաճախորդ",
    LanguageCode.EN_US: "Customer",
    LanguageCode.RU_RU: "Покупатель",
}


@dataclass(frozen=True)
class ReviewCursor:
    created_at: datetime
    id: UUID


def review_author_name(
    first_name: str | None,
    last_name: str | None,
    language: LanguageCode = LanguageCode.EN_US,
) -> str:
    """First name plus last initial ("Anna K."), never the full last name or the email."""
    first = (first_name or "").strip()
    last = (last_name or "").strip()
    if not first:
        return ANONYMOUS_AUTHOR_NAMES[language]
    if not last:
        return first
    return f"{first} {last[0].upper()}."


def _parse_review_cursor(cursor: str) -> ReviewCursor:
    payload = decode_cursor(cursor)

    if set(payload) != {"created_at", "id"}:
        raise InvalidCursorError("Invalid review cursor")

    created_at = payload.get("created_at")
    review_id = payload.get("id")
    if not isinstance(created_at, str) or not created_at:
        raise InvalidCursorError("Invalid review cursor")
    if not isinstance(review_id, str):
        raise InvalidCursorError("Invalid review cursor")

    try:
        parsed_created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        parsed_review_id = UUID(review_id)
    except ValueError as exc:
        raise InvalidCursorError("Invalid review cursor") from exc

    if parsed_created_at.tzinfo is None:
        raise InvalidCursorError("Invalid review cursor")

    return ReviewCursor(created_at=parsed_created_at, id=parsed_review_id)


def _review_cursor(review: ProductReviewRecord) -> str:
    return encode_cursor({"created_at": review.created_at, "id": review.id})


def to_public_review(
    review: ProductReviewRecord,
    language: LanguageCode,
) -> PublicProductReviewRead:
    return PublicProductReviewRead(
        id=review.id,
        rating=review.rating,
        comment=review.comment,
        author_name=review_author_name(review.author_first_name, review.author_last_name, language),
        created_at=review.created_at,
        updated_at=review.updated_at,
    )


def to_own_review(review: ProductReviewRecord, language: LanguageCode) -> OwnProductReviewRead:
    return OwnProductReviewRead(
        **to_public_review(review, language).model_dump(),
        status=review.status,
    )


async def list_product_reviews(
    pool: asyncpg.Pool,
    language: LanguageCode,
    product_id: UUID,
    limit: int,
    cursor: str | None,
) -> CursorPage[PublicProductReviewRead]:
    parsed_cursor = _parse_review_cursor(cursor) if cursor is not None else None
    reviews = await repository.list_published_reviews(
        pool,
        product_id,
        limit,
        (parsed_cursor.created_at, parsed_cursor.id) if parsed_cursor is not None else None,
    )
    # A product with reviews exists; only an empty page needs the extra lookup.
    if not reviews and not await repository.product_exists(pool, product_id):
        raise ProductNotFoundError

    next_cursor = _review_cursor(reviews[limit - 1]) if len(reviews) > limit else None
    return CursorPage(
        items=[to_public_review(review, language) for review in reviews[:limit]],
        limit=limit,
        next_cursor=next_cursor,
    )


async def get_my_product_review(
    pool: asyncpg.Pool,
    language: LanguageCode,
    product_id: UUID,
    user_id: UUID,
) -> MyProductReviewRead:
    eligibility = await repository.get_review_eligibility(pool, product_id, user_id)
    if not eligibility.product_exists:
        raise ProductNotFoundError

    review = await repository.get_user_review(pool, product_id, user_id)
    return MyProductReviewRead(
        can_review=eligibility.can_review,
        review=to_own_review(review, language) if review is not None else None,
    )


async def save_my_product_review(
    pool: asyncpg.Pool,
    language: LanguageCode,
    product_id: UUID,
    user_id: UUID,
    payload: ProductReviewUpsert,
) -> OwnProductReviewRead:
    eligibility = await repository.get_review_eligibility(pool, product_id, user_id)
    if not eligibility.product_exists:
        raise ProductNotFoundError
    if not eligibility.can_review:
        raise ProductReviewNotEligibleError

    review = await repository.upsert_user_review(
        pool,
        product_id,
        user_id,
        payload.rating,
        payload.comment,
    )
    return to_own_review(review, language)


async def delete_my_product_review(
    pool: asyncpg.Pool,
    product_id: UUID,
    user_id: UUID,
) -> None:
    if not await repository.delete_user_review(pool, product_id, user_id):
        raise ProductReviewNotFoundError
