from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi import status as http_status

from backend.apps.promotions.admin_service import (
    create_promo_code,
    delete_promo_code,
    get_promo_code,
    list_promo_codes,
    update_promo_code,
)
from backend.apps.promotions.schemas import (
    PromoCodeCreate,
    PromoCodeListResponse,
    PromoCodeRead,
    PromoCodeUpdate,
)
from backend.config.database import DbPool

router = APIRouter(prefix="/promo-codes", tags=["admin:promo-codes"])


@router.post("", response_model=PromoCodeRead, status_code=http_status.HTTP_201_CREATED)
async def create_admin_promo_code(payload: PromoCodeCreate, pool: DbPool) -> PromoCodeRead:
    return await create_promo_code(pool, payload)


@router.get("", response_model=PromoCodeListResponse)
async def list_admin_promo_codes(
    pool: DbPool,
    is_active: bool | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> PromoCodeListResponse:
    return await list_promo_codes(pool, is_active, page, limit)


@router.get("/{promo_code_id}", response_model=PromoCodeRead)
async def read_admin_promo_code(promo_code_id: UUID, pool: DbPool) -> PromoCodeRead:
    return await get_promo_code(pool, promo_code_id)


@router.patch("/{promo_code_id}", response_model=PromoCodeRead)
async def update_admin_promo_code(
    promo_code_id: UUID,
    payload: PromoCodeUpdate,
    pool: DbPool,
) -> PromoCodeRead:
    return await update_promo_code(pool, promo_code_id, payload)


@router.delete("/{promo_code_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_admin_promo_code(promo_code_id: UUID, pool: DbPool) -> Response:
    """Delete a code no order has used; deactivate a used code with PATCH instead."""
    await delete_promo_code(pool, promo_code_id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
