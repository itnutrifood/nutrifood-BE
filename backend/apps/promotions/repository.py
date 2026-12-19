from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import asyncpg

from backend.apps.common.db import rows_affected
from backend.apps.common.pagination import page_count, page_offset
from backend.apps.promotions.enums import PromoDiscountType
from backend.apps.promotions.exceptions import (
    DuplicatePromoCodeError,
    InvalidPromoCodeSettingsError,
    PromoCodeDeleteConflictError,
    PromoCodeNotFoundError,
    UnknownPromoCodeError,
)
from backend.apps.promotions.rules import (
    PromoCodeQuote,
    PromoCodeTerms,
    is_valid_promo_code,
    normalize_promo_code,
    quote_promo_code,
)
from backend.apps.promotions.schemas import (
    PromoCodeCreate,
    PromoCodeListResponse,
    PromoCodeRead,
    PromoCodeUpdate,
)

PROMO_CODE_TERMS_COLUMNS = """
    pc.id,
    pc.code,
    pc.discount_type,
    pc.discount_value,
    pc.max_discount_amount,
    pc.min_subtotal,
    pc.starts_at,
    pc.ends_at,
    pc.max_redemptions,
    pc.max_redemptions_per_user,
    pc.is_active
"""

PROMO_CODE_COLUMNS = f"""
    {PROMO_CODE_TERMS_COLUMNS},
    pc.description,
    pc.created_at,
    pc.updated_at
"""

# Redemptions on cancelled orders give the code back, so they count toward no limit.
PROMO_CODE_REDEMPTION_COUNT = """
    (
        SELECT count(*)
        FROM promo_code_redemptions AS r
        INNER JOIN orders AS ro ON ro.id = r.order_id
        WHERE r.promo_code_id = pc.id AND ro.status <> 'cancelled'
    )::integer AS redemption_count
"""

INVALID_SETTINGS_DETAIL = "Promo code settings are invalid"

UPDATABLE_COLUMNS = (
    "code",
    "discount_type",
    "discount_value",
    "max_discount_amount",
    "min_subtotal",
    "starts_at",
    "ends_at",
    "max_redemptions",
    "max_redemptions_per_user",
    "is_active",
    "description",
)


def promo_code_terms_from_record(record: Mapping[str, object]) -> PromoCodeTerms:
    return PromoCodeTerms(
        id=cast(UUID, record["id"]),
        code=cast(str, record["code"]),
        discount_type=PromoDiscountType(cast(str, record["discount_type"])),
        discount_value=cast(Decimal, record["discount_value"]),
        max_discount_amount=cast(Decimal | None, record["max_discount_amount"]),
        min_subtotal=cast(Decimal | None, record["min_subtotal"]),
        starts_at=cast(datetime | None, record["starts_at"]),
        ends_at=cast(datetime | None, record["ends_at"]),
        max_redemptions=cast(int | None, record["max_redemptions"]),
        max_redemptions_per_user=cast(int | None, record["max_redemptions_per_user"]),
        is_active=cast(bool, record["is_active"]),
    )


def promo_code_from_record(record: Mapping[str, object]) -> PromoCodeRead:
    return PromoCodeRead(
        id=cast(UUID, record["id"]),
        code=cast(str, record["code"]),
        discount_type=PromoDiscountType(cast(str, record["discount_type"])),
        discount_value=cast(Decimal, record["discount_value"]),
        max_discount_amount=cast(Decimal | None, record["max_discount_amount"]),
        min_subtotal=cast(Decimal | None, record["min_subtotal"]),
        starts_at=cast(datetime | None, record["starts_at"]),
        ends_at=cast(datetime | None, record["ends_at"]),
        max_redemptions=cast(int | None, record["max_redemptions"]),
        max_redemptions_per_user=cast(int | None, record["max_redemptions_per_user"]),
        is_active=cast(bool, record["is_active"]),
        description=cast(str | None, record["description"]),
        redemption_count=cast(int, record["redemption_count"]),
        created_at=cast(datetime, record["created_at"]),
        updated_at=cast(datetime, record["updated_at"]),
    )


def _db_value(value: object) -> object:
    return value.value if isinstance(value, PromoDiscountType) else value


async def create_promo_code(pool: asyncpg.Pool, payload: PromoCodeCreate) -> PromoCodeRead:
    try:
        row = cast(
            Mapping[str, object] | None,
            await pool.fetchrow(
                f"""
                INSERT INTO promo_codes AS pc (
                    code,
                    discount_type,
                    discount_value,
                    max_discount_amount,
                    min_subtotal,
                    starts_at,
                    ends_at,
                    max_redemptions,
                    max_redemptions_per_user,
                    is_active,
                    description
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                RETURNING {PROMO_CODE_COLUMNS}, 0 AS redemption_count
                """,
                payload.code,
                payload.discount_type.value,
                payload.discount_value,
                payload.max_discount_amount,
                payload.min_subtotal,
                payload.starts_at,
                payload.ends_at,
                payload.max_redemptions,
                payload.max_redemptions_per_user,
                payload.is_active,
                payload.description,
            ),
        )
    except asyncpg.UniqueViolationError as exc:
        raise DuplicatePromoCodeError from exc
    except asyncpg.CheckViolationError as exc:
        raise InvalidPromoCodeSettingsError(INVALID_SETTINGS_DETAIL) from exc

    if row is None:
        raise RuntimeError("Promo code insert did not return a row")
    return promo_code_from_record(row)


async def get_promo_code(pool: asyncpg.Pool, promo_code_id: UUID) -> PromoCodeRead:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {PROMO_CODE_COLUMNS}, {PROMO_CODE_REDEMPTION_COUNT}
            FROM promo_codes AS pc
            WHERE pc.id = $1
            """,
            promo_code_id,
        ),
    )
    if row is None:
        raise PromoCodeNotFoundError
    return promo_code_from_record(row)


async def list_promo_codes(
    pool: asyncpg.Pool,
    *,
    is_active: bool | None,
    page: int,
    limit: int,
) -> PromoCodeListResponse:
    params: list[Any] = []
    where_clause = ""
    if is_active is not None:
        params.append(is_active)
        where_clause = f"WHERE pc.is_active = ${len(params)}"

    count_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"SELECT count(*) AS total FROM promo_codes AS pc {where_clause}",
            *params,
        ),
    )
    total = cast(int, count_row["total"]) if count_row is not None else 0

    params.extend([limit, page_offset(page, limit)])
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {PROMO_CODE_COLUMNS}, {PROMO_CODE_REDEMPTION_COUNT}
            FROM promo_codes AS pc
            {where_clause}
            ORDER BY pc.created_at DESC, pc.id DESC
            LIMIT ${len(params) - 1}
            OFFSET ${len(params)}
            """,
            *params,
        ),
    )
    return PromoCodeListResponse(
        items=[promo_code_from_record(row) for row in rows],
        total=total,
        page=page,
        limit=limit,
        total_pages=page_count(total, limit),
    )


async def update_promo_code(
    pool: asyncpg.Pool,
    promo_code_id: UUID,
    payload: PromoCodeUpdate,
) -> PromoCodeRead:
    params: list[object] = []
    assignments: list[str] = []
    for column in UPDATABLE_COLUMNS:
        if column in payload.model_fields_set:
            params.append(_db_value(getattr(payload, column)))
            assignments.append(f"{column} = ${len(params)}")
    params.append(promo_code_id)

    try:
        row = cast(
            Mapping[str, object] | None,
            await pool.fetchrow(
                f"""
                WITH updated_promo_code AS (
                    UPDATE promo_codes AS pc
                    SET {", ".join(assignments)}
                    WHERE pc.id = ${len(params)}
                    RETURNING {PROMO_CODE_COLUMNS}
                )
                SELECT {PROMO_CODE_COLUMNS}, {PROMO_CODE_REDEMPTION_COUNT}
                FROM updated_promo_code AS pc
                """,
                *params,
            ),
        )
    except asyncpg.UniqueViolationError as exc:
        raise DuplicatePromoCodeError from exc
    except asyncpg.CheckViolationError as exc:
        raise InvalidPromoCodeSettingsError(INVALID_SETTINGS_DETAIL) from exc

    if row is None:
        raise PromoCodeNotFoundError
    return promo_code_from_record(row)


async def delete_promo_code(pool: asyncpg.Pool, promo_code_id: UUID) -> None:
    try:
        command_status = cast(
            str,
            await pool.execute("DELETE FROM promo_codes WHERE id = $1", promo_code_id),
        )
    except asyncpg.ForeignKeyViolationError as exc:
        # promo_code_redemptions restricts the delete once any order used the code.
        raise PromoCodeDeleteConflictError from exc
    if rows_affected(command_status) == 0:
        raise PromoCodeNotFoundError


async def quote_promo_code_for_user(
    connection: asyncpg.Connection | asyncpg.Pool,
    *,
    code: str,
    user_id: UUID,
    subtotal: Decimal,
    lock: bool,
) -> PromoCodeQuote:
    """Validate a customer's code against a subtotal and return the discount it gives.

    With lock=True, call inside a transaction: the code row stays locked until commit, so
    concurrent checkouts with the same code redeem it one at a time.
    """
    normalized_code = normalize_promo_code(code)
    if not is_valid_promo_code(normalized_code):
        raise UnknownPromoCodeError

    lock_clause = "FOR UPDATE OF pc" if lock else ""
    terms_row = cast(
        Mapping[str, object] | None,
        await connection.fetchrow(
            f"""
            SELECT {PROMO_CODE_TERMS_COLUMNS}
            FROM promo_codes AS pc
            WHERE pc.code = $1
            {lock_clause}
            """,
            normalized_code,
        ),
    )
    if terms_row is None:
        raise UnknownPromoCodeError
    terms = promo_code_terms_from_record(terms_row)

    # Count in a separate statement after taking the lock: a statement started after the
    # previous holder committed sees its redemption, so max_redemptions cannot be exceeded.
    counts_row = cast(
        Mapping[str, object] | None,
        await connection.fetchrow(
            """
            SELECT
                count(*)::integer AS redemption_count,
                (count(*) FILTER (WHERE r.user_id = $2))::integer AS user_redemption_count
            FROM promo_code_redemptions AS r
            INNER JOIN orders AS o ON o.id = r.order_id
            WHERE r.promo_code_id = $1 AND o.status <> 'cancelled'
            """,
            terms.id,
            user_id,
        ),
    )
    if counts_row is None:
        raise RuntimeError("Promo code redemption count did not return a row")

    return quote_promo_code(
        terms,
        subtotal=subtotal,
        now=datetime.now(UTC),
        redemption_count=cast(int, counts_row["redemption_count"]),
        user_redemption_count=cast(int, counts_row["user_redemption_count"]),
    )


async def record_redemption(
    connection: asyncpg.Connection,
    *,
    promo_code_id: UUID,
    user_id: UUID,
    order_id: UUID,
    discount_amount: Decimal,
) -> None:
    await connection.execute(
        """
        INSERT INTO promo_code_redemptions (promo_code_id, user_id, order_id, discount_amount)
        VALUES ($1, $2, $3, $4)
        """,
        promo_code_id,
        user_id,
        order_id,
        discount_amount,
    )
