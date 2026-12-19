from uuid import UUID

import asyncpg

from backend.apps.promotions import repository
from backend.apps.promotions.enums import PromoDiscountType
from backend.apps.promotions.exceptions import InvalidPromoCodeSettingsError
from backend.apps.promotions.rules import promo_code_settings_problem
from backend.apps.promotions.schemas import (
    PromoCodeCreate,
    PromoCodeListResponse,
    PromoCodeRead,
    PromoCodeUpdate,
)


async def create_promo_code(pool: asyncpg.Pool, payload: PromoCodeCreate) -> PromoCodeRead:
    return await repository.create_promo_code(pool, payload)


async def get_promo_code(pool: asyncpg.Pool, promo_code_id: UUID) -> PromoCodeRead:
    return await repository.get_promo_code(pool, promo_code_id)


async def list_promo_codes(
    pool: asyncpg.Pool,
    is_active: bool | None,
    page: int,
    limit: int,
) -> PromoCodeListResponse:
    return await repository.list_promo_codes(pool, is_active=is_active, page=page, limit=limit)


async def update_promo_code(
    pool: asyncpg.Pool,
    promo_code_id: UUID,
    payload: PromoCodeUpdate,
) -> PromoCodeRead:
    # Validate the settings the code will have after the patch, not only the patched fields.
    current = await repository.get_promo_code(pool, promo_code_id)
    merged = current.model_copy(update=payload.model_dump(exclude_unset=True))
    problem = promo_code_settings_problem(
        discount_type=PromoDiscountType(merged.discount_type),
        discount_value=merged.discount_value,
        max_discount_amount=merged.max_discount_amount,
        starts_at=merged.starts_at,
        ends_at=merged.ends_at,
    )
    if problem is not None:
        raise InvalidPromoCodeSettingsError(problem)
    return await repository.update_promo_code(pool, promo_code_id, payload)


async def delete_promo_code(pool: asyncpg.Pool, promo_code_id: UUID) -> None:
    await repository.delete_promo_code(pool, promo_code_id)
