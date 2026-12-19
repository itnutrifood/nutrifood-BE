from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from backend.apps.promotions.enums import PromoDiscountType
from backend.apps.promotions.schemas import PromoCodeInput


class PromoCodePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: PromoCodeInput


class PromoCodePreviewRead(BaseModel):
    """Cart totals with the code applied, as checkout would compute them now."""

    code: str
    discount_type: PromoDiscountType
    discount_value: Decimal
    discount_amount: Decimal
    subtotal: Decimal
    delivery_fee: Decimal
    total: Decimal
    currency: str
