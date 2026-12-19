from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import UUID

import asyncpg

from backend.apps.common.enums import LanguageCode
from backend.apps.common.exceptions import InvalidCursorError
from backend.apps.common.localization import (
    localized_items,
    localized_text,
    required_localized_text,
)
from backend.apps.common.pagination import (
    CursorPage,
    decode_cursor,
    encode_cursor,
)
from backend.apps.subscriptions import repository
from backend.apps.subscriptions.exceptions import SubscriptionPlanNotFoundError
from backend.apps.subscriptions.schemas import (
    PublicSubscriptionPlanDailyScheduleEntry,
    PublicSubscriptionPlanRead,
    PublicSubscriptionPlanSampleMeal,
    SubscriptionPlanDailyScheduleEntry,
    SubscriptionPlanRead,
    SubscriptionPlanSampleMealRecord,
    UserSubscriptionRead,
    UserSubscriptionRecord,
)

PublicSubscriptionPlanNotFoundError = SubscriptionPlanNotFoundError


@dataclass(frozen=True)
class SubscriptionPlanCursor:
    sort_order: int
    price: Decimal
    slug: str
    id: UUID


def _parse_subscription_plan_cursor(cursor: str) -> SubscriptionPlanCursor:
    payload = decode_cursor(cursor)

    sort_order = payload.get("sort_order")
    price = payload.get("price")
    slug = payload.get("slug")
    subscription_plan_id = payload.get("id")

    if isinstance(sort_order, bool) or not isinstance(sort_order, int):
        raise InvalidCursorError("Invalid subscription cursor")
    if not isinstance(price, str) or not price:
        raise InvalidCursorError("Invalid subscription cursor")
    if not isinstance(slug, str) or not slug:
        raise InvalidCursorError("Invalid subscription cursor")
    if not isinstance(subscription_plan_id, str):
        raise InvalidCursorError("Invalid subscription cursor")

    try:
        parsed_price = Decimal(price)
        parsed_subscription_plan_id = UUID(subscription_plan_id)
    except (InvalidOperation, ValueError) as exc:
        raise InvalidCursorError("Invalid subscription cursor") from exc

    return SubscriptionPlanCursor(
        sort_order=sort_order,
        price=parsed_price,
        slug=slug,
        id=parsed_subscription_plan_id,
    )


def _subscription_plan_cursor(subscription_plan: SubscriptionPlanRead) -> str:
    return encode_cursor(
        {
            "sort_order": subscription_plan.sort_order,
            "price": subscription_plan.price,
            "slug": subscription_plan.slug,
            "id": subscription_plan.id,
        }
    )


async def list_public_subscription_plans(
    pool: asyncpg.Pool,
    language: LanguageCode,
    is_popular: bool | None,
    limit: int,
    cursor: str | None,
) -> CursorPage[PublicSubscriptionPlanRead]:
    parsed_cursor: SubscriptionPlanCursor | None = None
    if cursor is not None:
        parsed_cursor = _parse_subscription_plan_cursor(cursor)

    subscription_plans = await repository.list_active_subscription_plans(
        pool,
        is_popular,
        limit,
        (
            parsed_cursor.sort_order,
            parsed_cursor.price,
            parsed_cursor.slug,
            parsed_cursor.id,
        )
        if parsed_cursor is not None
        else None,
    )
    next_cursor = (
        _subscription_plan_cursor(subscription_plans[limit - 1])
        if len(subscription_plans) > limit
        else None
    )
    page_subscription_plans = subscription_plans[:limit]
    sample_meals = await repository.list_subscription_plan_sample_meals(
        pool,
        [subscription_plan.id for subscription_plan in page_subscription_plans],
    )

    return CursorPage(
        items=[
            _public_subscription_plan(
                subscription_plan,
                language,
                sample_meals.get(subscription_plan.id, []),
            )
            for subscription_plan in page_subscription_plans
        ],
        limit=limit,
        next_cursor=next_cursor,
    )


async def get_public_subscription_plan(
    pool: asyncpg.Pool,
    language: LanguageCode,
    subscription_plan_id: UUID,
) -> PublicSubscriptionPlanRead:
    subscription_plan = await repository.get_active_subscription_plan(
        pool,
        subscription_plan_id,
    )
    return await _public_subscription_plan_with_sample_meals(pool, subscription_plan, language)


async def get_current_user_subscription(
    pool: asyncpg.Pool,
    user_id: UUID,
    language: LanguageCode,
) -> UserSubscriptionRead:
    subscription = await repository.get_active_user_subscription(pool, user_id)
    return await _user_subscription(pool, subscription, language)


async def activate_test_user_subscription(
    pool: asyncpg.Pool,
    user_id: UUID,
    subscription_plan_id: UUID,
    language: LanguageCode,
) -> tuple[UserSubscriptionRead, bool]:
    subscription, created = await repository.create_test_user_subscription(
        pool,
        user_id,
        subscription_plan_id,
    )
    return await _user_subscription(pool, subscription, language), created


async def cancel_user_subscription(
    pool: asyncpg.Pool,
    user_id: UUID,
    subscription_plan_id: UUID,
) -> None:
    await repository.cancel_user_subscription(pool, user_id, subscription_plan_id)


async def _user_subscription(
    pool: asyncpg.Pool,
    subscription: UserSubscriptionRecord,
    language: LanguageCode,
) -> UserSubscriptionRead:
    subscription_plan = await repository.get_subscription_plan(
        pool,
        subscription.subscription_plan_id,
    )
    return UserSubscriptionRead(
        id=subscription.id,
        status=subscription.status,
        activation_source=subscription.activation_source,
        started_at=subscription.started_at,
        cancelled_at=subscription.cancelled_at,
        plan=await _public_subscription_plan_with_sample_meals(
            pool,
            subscription_plan,
            language,
        ),
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
    )


async def _public_subscription_plan_with_sample_meals(
    pool: asyncpg.Pool,
    subscription_plan: SubscriptionPlanRead,
    language: LanguageCode,
) -> PublicSubscriptionPlanRead:
    sample_meals = await repository.list_subscription_plan_sample_meals(
        pool,
        [subscription_plan.id],
    )
    return _public_subscription_plan(
        subscription_plan,
        language,
        sample_meals.get(subscription_plan.id, []),
    )


def _public_sample_meal(
    sample_meal: SubscriptionPlanSampleMealRecord,
    language: LanguageCode,
) -> PublicSubscriptionPlanSampleMeal:
    return PublicSubscriptionPlanSampleMeal(
        id=sample_meal.id,
        slug=sample_meal.slug,
        title=required_localized_text(sample_meal.title, language),
        image_url=sample_meal.image_url,
        price=sample_meal.price,
    )


def _public_daily_schedule_entry(
    entry: SubscriptionPlanDailyScheduleEntry,
    language: LanguageCode,
) -> PublicSubscriptionPlanDailyScheduleEntry:
    return PublicSubscriptionPlanDailyScheduleEntry(
        time=entry.time,
        label=required_localized_text(entry.label.to_db(), language),
        meal_name=(
            localized_text(entry.meal_name.to_db(), language)
            if entry.meal_name is not None
            else None
        ),
        calories_kcal=entry.calories_kcal,
    )


def _daily_calories_total(entries: Sequence[SubscriptionPlanDailyScheduleEntry]) -> int | None:
    calories = [entry.calories_kcal for entry in entries if entry.calories_kcal is not None]
    return sum(calories) if calories else None


def _public_subscription_plan(
    subscription_plan: SubscriptionPlanRead,
    language: LanguageCode,
    sample_meals: Sequence[SubscriptionPlanSampleMealRecord],
) -> PublicSubscriptionPlanRead:
    return PublicSubscriptionPlanRead(
        id=subscription_plan.id,
        slug=subscription_plan.slug,
        name=required_localized_text(subscription_plan.name.to_db(), language),
        description=localized_text(subscription_plan.description.to_db(), language),
        price=subscription_plan.price,
        billing_interval=required_localized_text(
            subscription_plan.billing_interval.to_db(), language
        ),
        meal_count_label=localized_text(subscription_plan.meal_count_label.to_db(), language),
        is_popular=subscription_plan.is_popular,
        status=subscription_plan.status,
        sort_order=subscription_plan.sort_order,
        additional_info=localized_items(subscription_plan.additional_info.to_db(), language),
        tagline=localized_text(subscription_plan.tagline.to_db(), language),
        highlights=localized_items(subscription_plan.highlights.to_db(), language),
        perks=localized_items(subscription_plan.perks.to_db(), language),
        badge=subscription_plan.badge,
        image_url=subscription_plan.image_url,
        sample_meals=[_public_sample_meal(sample_meal, language) for sample_meal in sample_meals],
        daily_schedule=[
            _public_daily_schedule_entry(entry, language)
            for entry in subscription_plan.daily_schedule
        ],
        daily_calories_total=_daily_calories_total(subscription_plan.daily_schedule),
        created_at=subscription_plan.created_at,
        updated_at=subscription_plan.updated_at,
    )
