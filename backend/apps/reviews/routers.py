from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi import status as http_status

from backend.apps.accounts.dependencies import RequireAuth
from backend.apps.common.localization import LocaleFromPath, get_locale_from_path
from backend.apps.common.pagination import CursorPage
from backend.apps.reviews.schemas import (
    MyProductReviewRead,
    OwnProductReviewRead,
    ProductReviewUpsert,
    PublicProductReviewRead,
)
from backend.apps.reviews.service import (
    delete_my_product_review,
    get_my_product_review,
    list_product_reviews,
    save_my_product_review,
)
from backend.config.database import DbPool

# Mounted after the products router so /products/by-slug/{slug} keeps precedence.
router = APIRouter(
    prefix="/products",
    tags=["reviews"],
    dependencies=[Depends(get_locale_from_path)],
)


@router.get("/{product_id}/reviews", response_model=CursorPage[PublicProductReviewRead])
async def list_public_product_reviews(
    language: LocaleFromPath,
    product_id: UUID,
    pool: DbPool,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(min_length=1)] = None,
) -> CursorPage[PublicProductReviewRead]:
    return await list_product_reviews(pool, language, product_id, limit, cursor)


@router.get("/{product_id}/reviews/me", response_model=MyProductReviewRead)
async def read_current_user_product_review(
    language: LocaleFromPath,
    product_id: UUID,
    current_user: RequireAuth,
    pool: DbPool,
) -> MyProductReviewRead:
    return await get_my_product_review(pool, language, product_id, current_user.id)


@router.put("/{product_id}/reviews/me", response_model=OwnProductReviewRead)
async def upsert_current_user_product_review(
    language: LocaleFromPath,
    product_id: UUID,
    payload: ProductReviewUpsert,
    current_user: RequireAuth,
    pool: DbPool,
) -> OwnProductReviewRead:
    return await save_my_product_review(pool, language, product_id, current_user.id, payload)


@router.delete("/{product_id}/reviews/me", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_current_user_product_review(
    product_id: UUID,
    current_user: RequireAuth,
    pool: DbPool,
) -> Response:
    await delete_my_product_review(pool, product_id, current_user.id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
