from datetime import datetime
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from backend.apps.common.pagination import Page
from backend.apps.promotions.enums import PromoDiscountType
from backend.apps.promotions.rules import (
    is_valid_promo_code,
    normalize_promo_code,
    promo_code_settings_problem,
)

MAX_POSTGRES_INTEGER = 2_147_483_647


def _admin_promo_code(value: str) -> str:
    code = normalize_promo_code(value)
    if not is_valid_promo_code(code):
        raise ValueError("Promo code must be 3-64 letters, digits, '-' or '_'")
    return code


def _blank_as_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


# Admin input: normalised to uppercase and checked against the stored code format.
AdminPromoCode = Annotated[str, AfterValidator(_admin_promo_code)]
# Customer input: normalised only; a code that cannot exist is reported as not found.
PromoCodeInput = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=64),
]
# A blank promo code field from a client form means no code.
OptionalPromoCodeInput = Annotated[PromoCodeInput | None, BeforeValidator(_blank_as_none)]
DiscountValue = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
MaxDiscountAmount = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
MinSubtotal = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
RedemptionLimit = Annotated[int, Field(gt=0, le=MAX_POSTGRES_INTEGER)]
PromoCodeDescription = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
]

NON_NULLABLE_UPDATE_FIELDS = ("code", "discount_type", "discount_value", "is_active")


class PromoCodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: AdminPromoCode
    discount_type: PromoDiscountType
    discount_value: DiscountValue
    max_discount_amount: MaxDiscountAmount | None = None
    min_subtotal: MinSubtotal | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    max_redemptions: RedemptionLimit | None = None
    max_redemptions_per_user: RedemptionLimit | None = None
    is_active: bool = True
    description: PromoCodeDescription | None = None

    @model_validator(mode="after")
    def validate_settings(self) -> Self:
        problem = promo_code_settings_problem(
            discount_type=self.discount_type,
            discount_value=self.discount_value,
            max_discount_amount=self.max_discount_amount,
            starts_at=self.starts_at,
            ends_at=self.ends_at,
        )
        if problem is not None:
            raise ValueError(problem)
        return self


class PromoCodeUpdate(BaseModel):
    """Partial update; settings are re-validated against the stored code before saving."""

    model_config = ConfigDict(extra="forbid")

    code: AdminPromoCode | None = None
    discount_type: PromoDiscountType | None = None
    discount_value: DiscountValue | None = None
    max_discount_amount: MaxDiscountAmount | None = None
    min_subtotal: MinSubtotal | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    max_redemptions: RedemptionLimit | None = None
    max_redemptions_per_user: RedemptionLimit | None = None
    is_active: bool | None = None
    description: PromoCodeDescription | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field_name in NON_NULLABLE_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class PromoCodeRead(BaseModel):
    id: UUID
    code: str
    discount_type: PromoDiscountType
    discount_value: Decimal
    max_discount_amount: Decimal | None
    min_subtotal: Decimal | None
    starts_at: datetime | None
    ends_at: datetime | None
    max_redemptions: int | None
    max_redemptions_per_user: int | None
    is_active: bool
    description: str | None
    # Redemptions on orders that were not cancelled, the same count max_redemptions limits.
    redemption_count: int
    created_at: datetime
    updated_at: datetime


class PromoCodeListResponse(Page[PromoCodeRead]):
    pass
