from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from backend.apps.common.enums import LanguageCode, OrderStatus, PaymentMethod, PaymentStatus
from backend.apps.common.pagination import Page
from backend.apps.products.schemas import LocalizedText
from backend.apps.promotions.schemas import OptionalPromoCodeInput
from backend.apps.users.addresses.enums import AddressLocationSource, ArmeniaRegion, Country
from backend.apps.users.addresses.schemas import AddressLocation

ContactPhone = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=9,
        max_length=16,
        pattern=r"^\+[1-9][0-9]{7,14}$",
    ),
]
DeliveryNotes = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]
OrderNumber = Annotated[
    str,
    StringConstraints(pattern=r"^NF[23456789A-HJ-NP-Z]{9}$"),
]


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address_id: UUID
    payment_method: PaymentMethod
    contact_phone: ContactPhone
    requested_delivery_at: AwareDatetime | None = None
    delivery_notes: DeliveryNotes | None = None
    promo_code: OptionalPromoCodeInput = None


class DeliveryAddressSnapshot(BaseModel):
    country: Country
    region: ArmeniaRegion
    city: str
    street: str
    building_number: str
    entrance: str | None
    floor: str | None
    apartment: str | None
    formatted_address: str | None
    location: AddressLocation | None
    location_source: AddressLocationSource


class OrderItemRead(BaseModel):
    id: UUID
    product_id: UUID | None
    product_slug: str | None
    product_title: LocalizedText
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class OrderSummaryRead(BaseModel):
    id: UUID
    order_number: OrderNumber
    user_id: UUID
    status: OrderStatus
    email_language: LanguageCode = LanguageCode.EN_US
    payment_method: PaymentMethod
    payment_status: PaymentStatus
    subtotal: Decimal
    promo_code: str | None = None
    discount_amount: Decimal = Decimal("0.00")
    delivery_fee: Decimal
    total: Decimal
    currency: str
    customer_first_name: str | None
    customer_last_name: str | None
    customer_email: str
    contact_phone: str
    requested_delivery_at: datetime | None
    created_at: datetime
    updated_at: datetime
    item_count: int = 0
    preview_image_urls: list[str] = Field(default_factory=list)


class OrderStatusEventRead(BaseModel):
    status: OrderStatus
    created_at: datetime


class OrderRead(OrderSummaryRead):
    delivery_address: DeliveryAddressSnapshot
    delivery_notes: str | None
    items: list[OrderItemRead]
    status_history: list[OrderStatusEventRead] = Field(default_factory=list)


class OrderListResponse(Page[OrderSummaryRead]):
    pass


class OrderStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
    ]
