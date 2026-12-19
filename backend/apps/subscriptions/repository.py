import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import asyncpg

from backend.apps.common.db import json_array, json_object, rows_affected
from backend.apps.common.enums import (
    SubscriptionActivationSource,
    SubscriptionPlanStatus,
    UserSubscriptionStatus,
)
from backend.apps.common.pagination import page_count, page_offset
from backend.apps.subscriptions.enums import SubscriptionPlanBadge
from backend.apps.subscriptions.exceptions import (
    ActiveSubscriptionConflictError,
    DuplicateSubscriptionPlanSlugError,
    SubscriptionPlanDeleteConflictError,
    SubscriptionPlanNotFoundError,
    SubscriptionPlanSampleProductNotFoundError,
    UserSubscriptionNotFoundError,
)
from backend.apps.subscriptions.schemas import (
    LocalizedInfoItems,
    LocalizedText,
    OptionalLocalizedText,
    SubscriptionPlanCreate,
    SubscriptionPlanDailyScheduleEntry,
    SubscriptionPlanListResponse,
    SubscriptionPlanRead,
    SubscriptionPlanSampleMealRecord,
    SubscriptionPlanUpdate,
    UserSubscriptionRecord,
)

SUBSCRIPTION_PLAN_COLUMNS = """
    id,
    slug,
    name,
    description,
    price,
    billing_interval,
    meal_count_label,
    is_popular,
    status::text AS status,
    sort_order,
    additional_info,
    tagline,
    highlights,
    perks,
    badge,
    image_url,
    daily_schedule,
    created_at,
    updated_at
"""

SUBSCRIPTION_PLAN_SAMPLE_PRODUCT_IDS_COLUMN = """
    ARRAY(
        SELECT spp.product_id
        FROM subscription_plan_products AS spp
        WHERE spp.subscription_plan_id = subscription_plans.id
        ORDER BY spp.position
    ) AS sample_product_ids
"""

ADMIN_SUBSCRIPTION_PLAN_COLUMNS = (
    f"{SUBSCRIPTION_PLAN_COLUMNS},{SUBSCRIPTION_PLAN_SAMPLE_PRODUCT_IDS_COLUMN}"
)

USER_SUBSCRIPTION_COLUMNS = """
    id,
    user_id,
    subscription_plan_id,
    status::text AS status,
    activation_source::text AS activation_source,
    started_at,
    cancelled_at,
    created_at,
    updated_at
"""


def daily_schedule_from_db(value: object) -> list[SubscriptionPlanDailyScheduleEntry]:
    return [SubscriptionPlanDailyScheduleEntry.model_validate(item) for item in json_array(value)]


def subscription_plan_from_record(
    record: Mapping[str, object],
    sample_product_ids: Sequence[UUID] = (),
) -> SubscriptionPlanRead:
    badge = cast(str | None, record["badge"])
    return SubscriptionPlanRead(
        id=cast(UUID, record["id"]),
        slug=cast(str, record["slug"]),
        name=LocalizedText.model_validate(json_object(record["name"])),
        description=OptionalLocalizedText.model_validate(json_object(record["description"])),
        price=cast(Decimal, record["price"]),
        billing_interval=LocalizedText.model_validate(json_object(record["billing_interval"])),
        meal_count_label=OptionalLocalizedText.model_validate(
            json_object(record["meal_count_label"])
        ),
        is_popular=cast(bool, record["is_popular"]),
        status=SubscriptionPlanStatus(cast(str, record["status"])),
        sort_order=cast(int, record["sort_order"]),
        additional_info=LocalizedInfoItems.model_validate(json_object(record["additional_info"])),
        tagline=OptionalLocalizedText.model_validate(json_object(record["tagline"])),
        highlights=LocalizedInfoItems.model_validate(json_object(record["highlights"])),
        perks=LocalizedInfoItems.model_validate(json_object(record["perks"])),
        badge=SubscriptionPlanBadge(badge) if badge is not None else None,
        image_url=cast(str | None, record["image_url"]),
        daily_schedule=daily_schedule_from_db(record["daily_schedule"]),
        sample_product_ids=list(sample_product_ids),
        created_at=cast(datetime, record["created_at"]),
        updated_at=cast(datetime, record["updated_at"]),
    )


def admin_subscription_plan_from_record(record: Mapping[str, object]) -> SubscriptionPlanRead:
    return subscription_plan_from_record(
        record,
        cast(Sequence[UUID], record["sample_product_ids"]),
    )


def sample_meal_from_record(record: Mapping[str, object]) -> SubscriptionPlanSampleMealRecord:
    return SubscriptionPlanSampleMealRecord(
        subscription_plan_id=cast(UUID, record["subscription_plan_id"]),
        id=cast(UUID, record["id"]),
        slug=cast(str | None, record["slug"]),
        title={
            language: cast(str, value) for language, value in json_object(record["title"]).items()
        },
        image_url=cast(str | None, record["image_url"]),
        price=cast(Decimal, record["price"]),
    )


def user_subscription_from_record(record: Mapping[str, object]) -> UserSubscriptionRecord:
    return UserSubscriptionRecord(
        id=cast(UUID, record["id"]),
        user_id=cast(UUID, record["user_id"]),
        subscription_plan_id=cast(UUID, record["subscription_plan_id"]),
        status=UserSubscriptionStatus(cast(str, record["status"])),
        activation_source=SubscriptionActivationSource(cast(str, record["activation_source"])),
        started_at=cast(datetime, record["started_at"]),
        cancelled_at=cast(datetime | None, record["cancelled_at"]),
        created_at=cast(datetime, record["created_at"]),
        updated_at=cast(datetime, record["updated_at"]),
    )


def _optional_localized_text_db_value(value: OptionalLocalizedText | None) -> dict[str, str]:
    return value.to_db() if value is not None else {}


def _localized_info_items_db_value(value: LocalizedInfoItems | None) -> dict[str, list[str]]:
    return value.to_db() if value is not None else {}


def _daily_schedule_db_value(
    entries: Sequence[SubscriptionPlanDailyScheduleEntry] | None,
) -> list[dict[str, object]]:
    return [entry.to_db() for entry in entries or ()]


async def products_exist(pool: asyncpg.Pool, product_ids: Sequence[UUID]) -> bool:
    if not product_ids:
        return True

    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            "SELECT id FROM products WHERE id = ANY($1::uuid[])",
            list(product_ids),
        ),
    )
    existing_product_ids = {cast(UUID, row["id"]) for row in rows}
    return existing_product_ids == set(product_ids)


async def _replace_sample_products(
    connection: asyncpg.Connection,
    subscription_plan_id: UUID,
    product_ids: Sequence[UUID],
) -> None:
    await connection.execute(
        "DELETE FROM subscription_plan_products WHERE subscription_plan_id = $1",
        subscription_plan_id,
    )
    if not product_ids:
        return

    try:
        await connection.execute(
            """
            INSERT INTO subscription_plan_products (subscription_plan_id, product_id, position)
            SELECT $1, sample.product_id, sample.position::integer
            FROM unnest($2::uuid[]) WITH ORDINALITY AS sample(product_id, position)
            """,
            subscription_plan_id,
            list(product_ids),
        )
    except asyncpg.ForeignKeyViolationError as exc:
        raise SubscriptionPlanSampleProductNotFoundError from exc


async def create_subscription_plan(
    pool: asyncpg.Pool,
    payload: SubscriptionPlanCreate,
) -> SubscriptionPlanRead:
    async with pool.acquire() as connection, connection.transaction():
        try:
            row = cast(
                Mapping[str, object] | None,
                await connection.fetchrow(
                    f"""
                    INSERT INTO subscription_plans (
                        slug,
                        name,
                        description,
                        price,
                        billing_interval,
                        meal_count_label,
                        is_popular,
                        status,
                        sort_order,
                        additional_info,
                        tagline,
                        highlights,
                        perks,
                        badge,
                        image_url,
                        daily_schedule
                    )
                    VALUES (
                        $1,
                        $2::jsonb,
                        $3::jsonb,
                        $4,
                        $5::jsonb,
                        $6::jsonb,
                        $7,
                        $8::subscription_plan_status,
                        $9,
                        $10::jsonb,
                        $11::jsonb,
                        $12::jsonb,
                        $13::jsonb,
                        $14,
                        $15,
                        $16::jsonb
                    )
                    RETURNING {SUBSCRIPTION_PLAN_COLUMNS}
                    """,
                    payload.slug,
                    json.dumps(payload.name.to_db()),
                    json.dumps(payload.description.to_db()),
                    payload.price,
                    json.dumps(payload.billing_interval.to_db()),
                    json.dumps(payload.meal_count_label.to_db()),
                    payload.is_popular,
                    payload.status.value,
                    payload.sort_order,
                    json.dumps(payload.additional_info.to_db()),
                    json.dumps(payload.tagline.to_db()),
                    json.dumps(payload.highlights.to_db()),
                    json.dumps(payload.perks.to_db()),
                    payload.badge.value if payload.badge is not None else None,
                    payload.image_url,
                    json.dumps(_daily_schedule_db_value(payload.daily_schedule)),
                ),
            )
        except asyncpg.UniqueViolationError as exc:
            raise DuplicateSubscriptionPlanSlugError from exc

        if row is None:
            raise RuntimeError("Subscription plan insert did not return a row")

        if payload.sample_product_ids:
            await _replace_sample_products(
                connection,
                cast(UUID, row["id"]),
                payload.sample_product_ids,
            )

    return subscription_plan_from_record(row, payload.sample_product_ids)


async def get_subscription_plan(
    pool: asyncpg.Pool,
    subscription_plan_id: UUID,
) -> SubscriptionPlanRead:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {SUBSCRIPTION_PLAN_COLUMNS}
            FROM subscription_plans
            WHERE id = $1
            """,
            subscription_plan_id,
        ),
    )
    if row is None:
        raise SubscriptionPlanNotFoundError

    return subscription_plan_from_record(row)


async def get_admin_subscription_plan(
    pool: asyncpg.Pool,
    subscription_plan_id: UUID,
) -> SubscriptionPlanRead:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {ADMIN_SUBSCRIPTION_PLAN_COLUMNS}
            FROM subscription_plans
            WHERE id = $1
            """,
            subscription_plan_id,
        ),
    )
    if row is None:
        raise SubscriptionPlanNotFoundError

    return admin_subscription_plan_from_record(row)


async def list_subscription_plans(
    pool: asyncpg.Pool,
    status_filter: SubscriptionPlanStatus | None,
    is_popular: bool | None,
    page: int,
    limit: int,
) -> SubscriptionPlanListResponse:
    conditions: list[str] = []
    params: list[Any] = []

    if status_filter is not None:
        params.append(status_filter.value)
        conditions.append(f"status = ${len(params)}::subscription_plan_status")

    if is_popular is not None:
        params.append(is_popular)
        conditions.append(f"is_popular = ${len(params)}")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    count_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"SELECT count(*) AS total FROM subscription_plans {where_clause}",
            *params,
        ),
    )
    total = cast(int, count_row["total"]) if count_row is not None else 0

    params.extend([limit, page_offset(page, limit)])
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {ADMIN_SUBSCRIPTION_PLAN_COLUMNS}
            FROM subscription_plans
            {where_clause}
            ORDER BY sort_order, price, slug
            LIMIT ${len(params) - 1}
            OFFSET ${len(params)}
            """,
            *params,
        ),
    )

    return SubscriptionPlanListResponse(
        items=[admin_subscription_plan_from_record(row) for row in rows],
        total=total,
        page=page,
        limit=limit,
        total_pages=page_count(total, limit),
    )


async def update_subscription_plan(
    pool: asyncpg.Pool,
    subscription_plan_id: UUID,
    payload: SubscriptionPlanUpdate,
) -> SubscriptionPlanRead:
    assignments: list[str] = []
    params: list[Any] = []

    if "slug" in payload.model_fields_set:
        params.append(payload.slug)
        assignments.append(f"slug = ${len(params)}")
    if "name" in payload.model_fields_set:
        params.append(json.dumps(cast(LocalizedText, payload.name).to_db()))
        assignments.append(f"name = ${len(params)}::jsonb")
    if "description" in payload.model_fields_set:
        params.append(json.dumps(_optional_localized_text_db_value(payload.description)))
        assignments.append(f"description = ${len(params)}::jsonb")
    if "price" in payload.model_fields_set:
        params.append(payload.price)
        assignments.append(f"price = ${len(params)}")
    if "billing_interval" in payload.model_fields_set:
        params.append(json.dumps(cast(LocalizedText, payload.billing_interval).to_db()))
        assignments.append(f"billing_interval = ${len(params)}::jsonb")
    if "meal_count_label" in payload.model_fields_set:
        params.append(json.dumps(_optional_localized_text_db_value(payload.meal_count_label)))
        assignments.append(f"meal_count_label = ${len(params)}::jsonb")
    if "is_popular" in payload.model_fields_set:
        params.append(payload.is_popular)
        assignments.append(f"is_popular = ${len(params)}")
    if "status" in payload.model_fields_set:
        params.append(cast(SubscriptionPlanStatus, payload.status).value)
        assignments.append(f"status = ${len(params)}::subscription_plan_status")
    if "sort_order" in payload.model_fields_set:
        params.append(payload.sort_order)
        assignments.append(f"sort_order = ${len(params)}")
    if "additional_info" in payload.model_fields_set:
        params.append(json.dumps(_localized_info_items_db_value(payload.additional_info)))
        assignments.append(f"additional_info = ${len(params)}::jsonb")
    if "tagline" in payload.model_fields_set:
        params.append(json.dumps(_optional_localized_text_db_value(payload.tagline)))
        assignments.append(f"tagline = ${len(params)}::jsonb")
    if "highlights" in payload.model_fields_set:
        params.append(json.dumps(_localized_info_items_db_value(payload.highlights)))
        assignments.append(f"highlights = ${len(params)}::jsonb")
    if "perks" in payload.model_fields_set:
        params.append(json.dumps(_localized_info_items_db_value(payload.perks)))
        assignments.append(f"perks = ${len(params)}::jsonb")
    if "badge" in payload.model_fields_set:
        params.append(payload.badge.value if payload.badge is not None else None)
        assignments.append(f"badge = ${len(params)}")
    if "image_url" in payload.model_fields_set:
        params.append(payload.image_url)
        assignments.append(f"image_url = ${len(params)}")
    if "daily_schedule" in payload.model_fields_set:
        params.append(json.dumps(_daily_schedule_db_value(payload.daily_schedule)))
        assignments.append(f"daily_schedule = ${len(params)}::jsonb")
    if not assignments:
        # Only the sample products change; touch the plan so updated_at reflects the edit.
        assignments.append("updated_at = now()")

    params.append(subscription_plan_id)

    async with pool.acquire() as connection, connection.transaction():
        try:
            row = cast(
                Mapping[str, object] | None,
                await connection.fetchrow(
                    f"""
                    UPDATE subscription_plans
                    SET {", ".join(assignments)}
                    WHERE id = ${len(params)}
                    RETURNING {ADMIN_SUBSCRIPTION_PLAN_COLUMNS}
                    """,
                    *params,
                ),
            )
        except asyncpg.UniqueViolationError as exc:
            raise DuplicateSubscriptionPlanSlugError from exc

        if row is None:
            raise SubscriptionPlanNotFoundError

        if payload.sample_product_ids is None:
            return admin_subscription_plan_from_record(row)

        await _replace_sample_products(
            connection,
            subscription_plan_id,
            payload.sample_product_ids,
        )

    return subscription_plan_from_record(row, payload.sample_product_ids)


async def delete_subscription_plan(pool: asyncpg.Pool, subscription_plan_id: UUID) -> None:
    try:
        command_status = cast(
            str,
            await pool.execute(
                "DELETE FROM subscription_plans WHERE id = $1",
                subscription_plan_id,
            ),
        )
    except asyncpg.ForeignKeyViolationError as exc:
        raise SubscriptionPlanDeleteConflictError from exc

    if rows_affected(command_status) == 0:
        raise SubscriptionPlanNotFoundError


async def list_active_subscription_plans(
    pool: asyncpg.Pool,
    is_popular: bool | None,
    limit: int,
    cursor: tuple[int, Decimal, str, UUID] | None,
) -> list[SubscriptionPlanRead]:
    params: list[object] = [SubscriptionPlanStatus.ACTIVE.value]
    conditions = ["status = $1::subscription_plan_status"]

    if is_popular is not None:
        params.append(is_popular)
        conditions.append(f"is_popular = ${len(params)}")

    if cursor is not None:
        params.extend(cursor)
        conditions.append(
            f"""
            (sort_order, price, slug, id) >
            (${len(params) - 3}, ${len(params) - 2}, ${len(params) - 1}, ${len(params)})
            """
        )

    params.append(limit + 1)
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {SUBSCRIPTION_PLAN_COLUMNS}
            FROM subscription_plans
            WHERE {" AND ".join(conditions)}
            ORDER BY sort_order, price, slug, id
            LIMIT ${len(params)}
            """,
            *params,
        ),
    )
    return [subscription_plan_from_record(row) for row in rows]


async def get_active_subscription_plan(
    pool: asyncpg.Pool,
    subscription_plan_id: UUID,
) -> SubscriptionPlanRead:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {SUBSCRIPTION_PLAN_COLUMNS}
            FROM subscription_plans
            WHERE id = $1
                AND status = $2::subscription_plan_status
            """,
            subscription_plan_id,
            SubscriptionPlanStatus.ACTIVE.value,
        ),
    )
    if row is None:
        raise SubscriptionPlanNotFoundError

    return subscription_plan_from_record(row)


async def list_subscription_plan_sample_meals(
    pool: asyncpg.Pool,
    subscription_plan_ids: Sequence[UUID],
) -> dict[UUID, list[SubscriptionPlanSampleMealRecord]]:
    if not subscription_plan_ids:
        return {}

    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            """
            SELECT
                spp.subscription_plan_id,
                p.id,
                p.slug,
                p.title,
                p.images -> 0 ->> 'url' AS image_url,
                p.price
            FROM subscription_plan_products AS spp
            INNER JOIN products AS p ON p.id = spp.product_id
            WHERE spp.subscription_plan_id = ANY($1::uuid[])
            ORDER BY spp.subscription_plan_id, spp.position
            """,
            list(subscription_plan_ids),
        ),
    )

    sample_meals: dict[UUID, list[SubscriptionPlanSampleMealRecord]] = {}
    for row in rows:
        sample_meal = sample_meal_from_record(row)
        sample_meals.setdefault(sample_meal.subscription_plan_id, []).append(sample_meal)
    return sample_meals


async def get_active_user_subscription(
    pool: asyncpg.Pool,
    user_id: UUID,
) -> UserSubscriptionRecord:
    row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {USER_SUBSCRIPTION_COLUMNS}
            FROM user_subscriptions
            WHERE user_id = $1
                AND status = $2::user_subscription_status
            """,
            user_id,
            UserSubscriptionStatus.ACTIVE.value,
        ),
    )
    if row is None:
        raise UserSubscriptionNotFoundError

    return user_subscription_from_record(row)


async def create_test_user_subscription(
    pool: asyncpg.Pool,
    user_id: UUID,
    subscription_plan_id: UUID,
) -> tuple[UserSubscriptionRecord, bool]:
    async with pool.acquire() as connection, connection.transaction():
        await connection.fetchval(
            "SELECT id FROM users WHERE id = $1 FOR UPDATE",
            user_id,
        )

        current_row = cast(
            Mapping[str, object] | None,
            await connection.fetchrow(
                f"""
                SELECT {USER_SUBSCRIPTION_COLUMNS}
                FROM user_subscriptions
                WHERE user_id = $1
                    AND status = $2::user_subscription_status
                """,
                user_id,
                UserSubscriptionStatus.ACTIVE.value,
            ),
        )
        if current_row is not None:
            current_subscription = user_subscription_from_record(current_row)
            if current_subscription.subscription_plan_id != subscription_plan_id:
                raise ActiveSubscriptionConflictError(current_subscription.subscription_plan_id)
            return current_subscription, False

        plan_id = await connection.fetchval(
            """
            SELECT id
            FROM subscription_plans
            WHERE id = $1
                AND status = $2::subscription_plan_status
            FOR SHARE
            """,
            subscription_plan_id,
            SubscriptionPlanStatus.ACTIVE.value,
        )
        if plan_id is None:
            raise SubscriptionPlanNotFoundError

        row = cast(
            Mapping[str, object] | None,
            await connection.fetchrow(
                f"""
                INSERT INTO user_subscriptions (
                    user_id,
                    subscription_plan_id,
                    activation_source
                )
                VALUES ($1, $2, $3::subscription_activation_source)
                RETURNING {USER_SUBSCRIPTION_COLUMNS}
                """,
                user_id,
                subscription_plan_id,
                SubscriptionActivationSource.TEST_BYPASS.value,
            ),
        )
        if row is None:
            raise RuntimeError("User subscription insert did not return a row")

        return user_subscription_from_record(row), True


async def cancel_user_subscription(
    pool: asyncpg.Pool,
    user_id: UUID,
    subscription_plan_id: UUID,
) -> None:
    async with pool.acquire() as connection, connection.transaction():
        await connection.fetchval(
            "SELECT id FROM users WHERE id = $1 FOR UPDATE",
            user_id,
        )
        await connection.execute(
            """
            UPDATE user_subscriptions
            SET status = $3::user_subscription_status,
                cancelled_at = now()
            WHERE user_id = $1
                AND subscription_plan_id = $2
                AND status = $4::user_subscription_status
            """,
            user_id,
            subscription_plan_id,
            UserSubscriptionStatus.CANCELLED.value,
            UserSubscriptionStatus.ACTIVE.value,
        )
