from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi import status as http_status

from backend.apps.reviews.admin_service import (
    delete_review,
    list_reviews,
    update_review_status,
)
from backend.apps.reviews.enums import ReviewStatus
from backend.apps.reviews.schemas import (
    AdminProductReviewListResponse,
    AdminProductReviewRead,
    AdminProductReviewStatusUpdate,
)
from backend.config.database import DbPool

router = APIRouter(prefix="/reviews", tags=["admin:reviews"])


@router.get("", response_model=AdminProductReviewListResponse)
async def list_admin_reviews(
    pool: DbPool,
    product_id: UUID | None = None,
    status_filter: Annotated[ReviewStatus | None, Query(alias="status")] = None,
    rating: Annotated[int | None, Query(ge=1, le=5)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> AdminProductReviewListResponse:
    return await list_reviews(pool, product_id, status_filter, rating, page, limit)


@router.patch("/{review_id}", response_model=AdminProductReviewRead)
async def update_admin_review_status(
    review_id: UUID,
    payload: AdminProductReviewStatusUpdate,
    pool: DbPool,
) -> AdminProductReviewRead:
    return await update_review_status(pool, review_id, payload.status)


@router.delete("/{review_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_admin_review(review_id: UUID, pool: DbPool) -> Response:
    await delete_review(pool, review_id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
