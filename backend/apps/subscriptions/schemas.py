from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from backend.apps.common.enums import (
    LanguageCode,
    SubscriptionActivationSource,
    SubscriptionPlanStatus,
    UserSubscriptionStatus,
)
from backend.apps.common.pagination import Page
from backend.apps.subscriptions.enums import SubscriptionPlanBadge

SubscriptionPlanSlug = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=120,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    ),
]
LocalizedShortTextValue = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]
LocalizedLongTextValue = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
]
SubscriptionPlanInfoItem = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]
SubscriptionPlanPrice = Annotated[
    Decimal,
    Field(ge=Decimal("0"), max_digits=10, decimal_places=2),
]
SortOrder = Annotated[int, Field(ge=0, le=2_147_483_647)]
SubscriptionPlanImageUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2048),
]
MAX_SUBSCRIPTION_PLAN_SAMPLE_PRODUCTS = 20
MAX_SUBSCRIPTION_PLAN_DAILY_SCHEDULE_ENTRIES = 10
MAX_DAILY_SCHEDULE_CALORIES_KCAL = 5_000
NULLABLE_SUBSCRIPTION_PLAN_FIELDS = frozenset({"badge", "image_url"})
# 24-hour "HH:MM"; zero padding keeps string order equal to chronological order.
DailyScheduleTime = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"),
]
DailyScheduleCalories = Annotated[
    int,
    Field(strict=True, ge=0, le=MAX_DAILY_SCHEDULE_CALORIES_KCAL),
]


def _validate_unique_sample_product_ids(sample_product_ids: Sequence[UUID]) -> None:
    if len(sample_product_ids) != len(set(sample_product_ids)):
        raise ValueError("sample_product_ids cannot contain duplicates")


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)

    hy_am: LocalizedShortTextValue = Field(alias="HY-AM")
    en_us: LocalizedShortTextValue = Field(alias="EN-US")
    ru_ru: LocalizedShortTextValue = Field(alias="RU-RU")

    def to_db(self) -> dict[str, str]:
        return {
            LanguageCode.HY_AM.value: self.hy_am,
            LanguageCode.EN_US.value: self.en_us,
            LanguageCode.RU_RU.value: self.ru_ru,
        }

    @model_serializer(mode="plain")
    def serialize_model(self) -> dict[str, str]:
        return self.to_db()


class OptionalLocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)

    hy_am: LocalizedLongTextValue | None = Field(default=None, alias="HY-AM")
    en_us: LocalizedLongTextValue | None = Field(default=None, alias="EN-US")
    ru_ru: LocalizedLongTextValue | None = Field(default=None, alias="RU-RU")

    def to_db(self) -> dict[str, str]:
        values = {
            LanguageCode.HY_AM.value: self.hy_am,
            LanguageCode.EN_US.value: self.en_us,
            LanguageCode.RU_RU.value: self.ru_ru,
        }
        return {language: value for language, value in values.items() if value is not None}

    @model_serializer(mode="plain")
    def serialize_model(self) -> dict[str, str]:
        return self.to_db()


class LocalizedInfoItems(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)

    hy_am: list[SubscriptionPlanInfoItem] | None = Field(
        default=None,
        alias="HY-AM",
        min_length=1,
        max_length=50,
    )
    en_us: list[SubscriptionPlanInfoItem] | None = Field(
        default=None,
        alias="EN-US",
        min_length=1,
        max_length=50,
    )
    ru_ru: list[SubscriptionPlanInfoItem] | None = Field(
        default=None,
        alias="RU-RU",
        min_length=1,
        max_length=50,
    )

    def to_db(self) -> dict[str, list[str]]:
        values: dict[str, list[str] | None] = {
            LanguageCode.HY_AM.value: self.hy_am,
            LanguageCode.EN_US.value: self.en_us,
            LanguageCode.RU_RU.value: self.ru_ru,
        }
        return {language: value for language, value in values.items() if value is not None}

    @model_serializer(mode="plain")
    def serialize_model(self) -> dict[str, list[str]]:
        return self.to_db()


class OptionalLocalizedShortText(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)

    hy_am: LocalizedShortTextValue | None = Field(default=None, alias="HY-AM")
    en_us: LocalizedShortTextValue | None = Field(default=None, alias="EN-US")
    ru_ru: LocalizedShortTextValue | None = Field(default=None, alias="RU-RU")

    def to_db(self) -> dict[str, str]:
        values = {
            LanguageCode.HY_AM.value: self.hy_am,
            LanguageCode.EN_US.value: self.en_us,
            LanguageCode.RU_RU.value: self.ru_ru,
        }
        return {language: value for language, value in values.items() if value is not None}

    @model_serializer(mode="plain")
    def serialize_model(self) -> dict[str, str]:
        return self.to_db()


class SubscriptionPlanDailyScheduleEntry(BaseModel):
    """One timed meal of a plan's day, e.g. 08:00 Breakfast, "Protein oats", 420 kcal."""

    model_config = ConfigDict(extra="forbid")

    time: DailyScheduleTime
    label: LocalizedText
    meal_name: OptionalLocalizedShortText | None = None
    calories_kcal: DailyScheduleCalories | None = None

    @field_validator("meal_name")
    @classmethod
    def normalize_empty_meal_name(
        cls,
        value: OptionalLocalizedShortText | None,
    ) -> OptionalLocalizedShortText | None:
        # A meal name without any language is the same as no meal name.
        if value is not None and not value.to_db():
            return None
        return value

    def to_db(self) -> dict[str, object]:
        entry: dict[str, object] = {"time": self.time, "label": self.label.to_db()}
        if self.meal_name is not None:
            entry["meal_name"] = self.meal_name.to_db()
        if self.calories_kcal is not None:
            entry["calories_kcal"] = self.calories_kcal
        return entry


def _validate_daily_schedule_order(
    entries: list[SubscriptionPlanDailyScheduleEntry],
) -> list[SubscriptionPlanDailyScheduleEntry]:
    times = [entry.time for entry in entries]
    if len(times) != len(set(times)):
        raise ValueError("daily_schedule times must be unique")
    if times != sorted(times):
        raise ValueError("daily_schedule entries must be ordered by ascending time")
    return entries


# Entries are stored in the order given, which must be strictly ascending by time; the API
# rejects unordered or duplicate times instead of silently re-sorting them.
SubscriptionPlanDailySchedule = Annotated[
    list[SubscriptionPlanDailyScheduleEntry],
    Field(max_length=MAX_SUBSCRIPTION_PLAN_DAILY_SCHEDULE_ENTRIES),
    AfterValidator(_validate_daily_schedule_order),
]


class SubscriptionPlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: SubscriptionPlanSlug
    name: LocalizedText
    description: OptionalLocalizedText = Field(default_factory=OptionalLocalizedText)
    price: SubscriptionPlanPrice
    billing_interval: LocalizedText
    meal_count_label: OptionalLocalizedText = Field(default_factory=OptionalLocalizedText)
    is_popular: bool = False
    status: SubscriptionPlanStatus = SubscriptionPlanStatus.ACTIVE
    sort_order: SortOrder = 0
    additional_info: LocalizedInfoItems = Field(default_factory=LocalizedInfoItems)
    tagline: OptionalLocalizedText = Field(default_factory=OptionalLocalizedText)
    highlights: LocalizedInfoItems = Field(default_factory=LocalizedInfoItems)
    perks: LocalizedInfoItems = Field(default_factory=LocalizedInfoItems)
    badge: SubscriptionPlanBadge | None = None
    image_url: SubscriptionPlanImageUrl | None = None
    sample_product_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_SUBSCRIPTION_PLAN_SAMPLE_PRODUCTS,
    )
    daily_schedule: SubscriptionPlanDailySchedule = Field(default_factory=list)

    @field_validator("sample_product_ids")
    @classmethod
    def validate_sample_product_ids(cls, value: list[UUID]) -> list[UUID]:
        _validate_unique_sample_product_ids(value)
        return value


class SubscriptionPlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: SubscriptionPlanSlug | None = None
    name: LocalizedText | None = None
    description: OptionalLocalizedText | None = None
    price: SubscriptionPlanPrice | None = None
    billing_interval: LocalizedText | None = None
    meal_count_label: OptionalLocalizedText | None = None
    is_popular: bool | None = None
    status: SubscriptionPlanStatus | None = None
    sort_order: SortOrder | None = None
    additional_info: LocalizedInfoItems | None = None
    tagline: OptionalLocalizedText | None = None
    highlights: LocalizedInfoItems | None = None
    perks: LocalizedInfoItems | None = None
    badge: SubscriptionPlanBadge | None = None
    image_url: SubscriptionPlanImageUrl | None = None
    sample_product_ids: list[UUID] | None = Field(
        default=None,
        max_length=MAX_SUBSCRIPTION_PLAN_SAMPLE_PRODUCTS,
    )
    # Replaces the whole schedule; [] clears it and null is rejected.
    daily_schedule: SubscriptionPlanDailySchedule | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")

        for field_name in self.model_fields_set - NULLABLE_SUBSCRIPTION_PLAN_FIELDS:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        if self.sample_product_ids is not None:
            _validate_unique_sample_product_ids(self.sample_product_ids)

        return self


class SubscriptionPlanRead(BaseModel):
    id: UUID
    slug: str
    name: LocalizedText
    description: OptionalLocalizedText
    price: Decimal
    billing_interval: LocalizedText
    meal_count_label: OptionalLocalizedText
    is_popular: bool
    status: SubscriptionPlanStatus
    sort_order: int
    additional_info: LocalizedInfoItems
    tagline: OptionalLocalizedText
    highlights: LocalizedInfoItems
    perks: LocalizedInfoItems
    badge: SubscriptionPlanBadge | None
    image_url: str | None
    daily_schedule: list[SubscriptionPlanDailyScheduleEntry]
    sample_product_ids: list[UUID] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SubscriptionPlanListResponse(Page[SubscriptionPlanRead]):
    pass


class SubscriptionPlanSampleMealRecord(BaseModel):
    subscription_plan_id: UUID
    id: UUID
    slug: str | None
    title: dict[str, str]
    image_url: str | None
    price: Decimal


class PublicSubscriptionPlanSampleMeal(BaseModel):
    id: UUID
    slug: str | None
    title: str
    image_url: str | None
    price: Decimal


class PublicSubscriptionPlanDailyScheduleEntry(BaseModel):
    time: str
    label: str
    meal_name: str | None
    calories_kcal: int | None


class PublicSubscriptionPlanRead(BaseModel):
    id: UUID
    slug: str
    name: str
    description: str | None
    price: Decimal
    billing_interval: str
    meal_count_label: str | None
    is_popular: bool
    status: SubscriptionPlanStatus
    sort_order: int
    additional_info: list[str]
    tagline: str | None
    highlights: list[str]
    perks: list[str]
    badge: SubscriptionPlanBadge | None
    image_url: str | None
    sample_meals: list[PublicSubscriptionPlanSampleMeal]
    daily_schedule: list[PublicSubscriptionPlanDailyScheduleEntry]
    daily_calories_total: int | None
    created_at: datetime
    updated_at: datetime


class UserSubscriptionRecord(BaseModel):
    id: UUID
    user_id: UUID
    subscription_plan_id: UUID
    status: UserSubscriptionStatus
    activation_source: SubscriptionActivationSource
    started_at: datetime
    cancelled_at: datetime | None
    created_at: datetime
    updated_at: datetime


class UserSubscriptionRead(BaseModel):
    id: UUID
    status: UserSubscriptionStatus
    activation_source: SubscriptionActivationSource
    started_at: datetime
    cancelled_at: datetime | None
    plan: PublicSubscriptionPlanRead
    created_at: datetime
    updated_at: datetime
