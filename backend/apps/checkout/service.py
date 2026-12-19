import hashlib
import json
import logging
from uuid import UUID

import asyncpg
import sentry_sdk

from backend.apps.checkout import repository
from backend.apps.checkout.schemas import PromoCodePreviewRead
from backend.apps.common.enums import LanguageCode
from backend.apps.notifications.tasks import notify_order_placed
from backend.apps.orders.schemas import OrderRead, PlaceOrderRequest
from backend.apps.orders.tasks import send_order_preparing_email

logger = logging.getLogger(__name__)


def request_fingerprint(payload: PlaceOrderRequest) -> str:
    request_data = payload.model_dump(mode="json")
    # The promo code is part of the request, so replaying a key with another code conflicts.
    # Without a code the field is left out, keeping fingerprints of earlier requests stable.
    if request_data.get("promo_code") is None:
        request_data.pop("promo_code", None)
    canonical_payload = json.dumps(
        request_data,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


async def place_order(
    pool: asyncpg.Pool,
    user_id: UUID,
    payload: PlaceOrderRequest,
    idempotency_key: str,
    currency: str,
    language: LanguageCode,
) -> OrderRead:
    result = await repository.place_order(
        pool,
        user_id,
        payload,
        idempotency_key,
        request_fingerprint(payload),
        currency,
        language,
    )
    if result.created:
        try:
            send_order_preparing_email.delay(str(result.order.id), language.value)
        except Exception:
            sentry_sdk.capture_exception()
            logger.exception(
                "Could not enqueue order preparation email order_id=%s",
                result.order.id,
            )
        try:
            notify_order_placed.delay(str(result.order.id))
        except Exception:
            sentry_sdk.capture_exception()
            logger.exception(
                "Could not enqueue order placed notification order_id=%s",
                result.order.id,
            )
    return result.order


async def preview_promo_code(
    pool: asyncpg.Pool,
    user_id: UUID,
    code: str,
    currency: str,
) -> PromoCodePreviewRead:
    preview = await repository.preview_promo_code(pool, user_id, code)
    quote = preview.quote
    return PromoCodePreviewRead(
        code=quote.code,
        discount_type=quote.discount_type,
        discount_value=quote.discount_value,
        discount_amount=quote.discount_amount,
        subtotal=preview.subtotal,
        delivery_fee=preview.delivery_fee,
        total=preview.subtotal - quote.discount_amount + preview.delivery_fee,
        currency=currency,
    )
