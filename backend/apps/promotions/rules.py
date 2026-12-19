"""Pure promo code rules: code format, admin settings, usability, and discount maths."""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from backend.apps.promotions.enums import PromoDiscountType
from backend.apps.promotions.exceptions import (
    InactivePromoCodeError,
    PromoCodeExpiredError,
    PromoCodeLimitReachedError,
    PromoCodeMinSubtotalNotMetError,
    PromoCodeNotStartedError,
    PromoCodeUserLimitReachedError,
)

CENT = Decimal("0.01")
PROMO_CODE_PATTERN = re.compile(r"^[A-Z0-9_-]{3,64}$")


@dataclass(frozen=True)
class PromoCodeTerms:
    """The stored settings that decide whether and how much a code discounts."""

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


@dataclass(frozen=True)
class PromoCodeQuote:
    """A usable code and the discount it gives on one subtotal."""

    promo_code_id: UUID
    code: str
    discount_type: PromoDiscountType
    discount_value: Decimal
    discount_amount: Decimal


def normalize_promo_code(value: str) -> str:
    return value.strip().upper()


def is_valid_promo_code(code: str) -> bool:
    return PROMO_CODE_PATTERN.fullmatch(code) is not None


def promo_code_settings_problem(
    *,
    discount_type: PromoDiscountType,
    discount_value: Decimal,
    max_discount_amount: Decimal | None,
    starts_at: datetime | None,
    ends_at: datetime | None,
) -> str | None:
    """Return why a combination of settings is invalid, or None; shared by create and update."""
    if discount_type is PromoDiscountType.PERCENT and discount_value > 100:
        return "A percent discount cannot be more than 100"
    if discount_type is PromoDiscountType.FIXED and max_discount_amount is not None:
        return "max_discount_amount only applies to percent discounts"
    if starts_at is not None and ends_at is not None and ends_at <= starts_at:
        return "ends_at must be after starts_at"
    return None


def calculate_discount(
    subtotal: Decimal,
    discount_type: PromoDiscountType,
    discount_value: Decimal,
    max_discount_amount: Decimal | None = None,
) -> Decimal:
    """Discount on the items subtotal; the delivery fee is never discounted."""
    if discount_type is PromoDiscountType.PERCENT:
        discount = (subtotal * discount_value / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        if max_discount_amount is not None:
            discount = min(discount, max_discount_amount)
    else:
        discount = discount_value
    return max(min(discount, subtotal), Decimal(0)).quantize(CENT, rounding=ROUND_HALF_UP)


def ensure_promo_code_usable(
    terms: PromoCodeTerms,
    *,
    subtotal: Decimal,
    now: datetime,
    redemption_count: int,
    user_redemption_count: int,
) -> None:
    """Raise the first reason the code cannot be used; counts exclude cancelled orders."""
    if not terms.is_active:
        raise InactivePromoCodeError
    if terms.starts_at is not None and now < terms.starts_at:
        raise PromoCodeNotStartedError
    if terms.ends_at is not None and now >= terms.ends_at:
        raise PromoCodeExpiredError
    if terms.min_subtotal is not None and subtotal < terms.min_subtotal:
        raise PromoCodeMinSubtotalNotMetError(terms.min_subtotal)
    if terms.max_redemptions is not None and redemption_count >= terms.max_redemptions:
        raise PromoCodeLimitReachedError
    if (
        terms.max_redemptions_per_user is not None
        and user_redemption_count >= terms.max_redemptions_per_user
    ):
        raise PromoCodeUserLimitReachedError


def quote_promo_code(
    terms: PromoCodeTerms,
    *,
    subtotal: Decimal,
    now: datetime,
    redemption_count: int,
    user_redemption_count: int,
) -> PromoCodeQuote:
    ensure_promo_code_usable(
        terms,
        subtotal=subtotal,
        now=now,
        redemption_count=redemption_count,
        user_redemption_count=user_redemption_count,
    )
    return PromoCodeQuote(
        promo_code_id=terms.id,
        code=terms.code,
        discount_type=terms.discount_type,
        discount_value=terms.discount_value,
        discount_amount=calculate_discount(
            subtotal,
            terms.discount_type,
            terms.discount_value,
            terms.max_discount_amount,
        ),
    )
