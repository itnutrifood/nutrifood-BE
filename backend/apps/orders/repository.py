from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import asyncpg

from backend.apps.common.db import json_object
from backend.apps.common.enums import LanguageCode, OrderStatus, PaymentMethod, PaymentStatus
from backend.apps.common.pagination import page_count, page_offset
from backend.apps.orders.exceptions import OrderNotFoundError
from backend.apps.orders.schemas import (
    DeliveryAddressSnapshot,
    OrderItemRead,
    OrderListResponse,
    OrderRead,
    OrderStatusEventRead,
    OrderSummaryRead,
)
from backend.apps.products.schemas import LocalizedText
from backend.apps.users.addresses.enums import AddressLocationSource, ArmeniaRegion, Country
from backend.apps.users.addresses.schemas import AddressLocation

ORDER_COLUMNS = """
    o.id,
    o.order_number,
    o.user_id,
    o.status,
    o.email_language,
    o.payment_method,
    o.payment_status,
    o.subtotal,
    o.promo_code,
    o.discount_amount,
    o.delivery_fee,
    o.total,
    o.currency,
    o.customer_first_name,
    o.customer_last_name,
    o.customer_email,
    o.contact_phone,
    o.delivery_address_id,
    o.delivery_country,
    o.delivery_region,
    o.delivery_city,
    o.delivery_street,
    o.delivery_building_number,
    o.delivery_entrance,
    o.delivery_floor,
    o.delivery_apartment,
    o.delivery_latitude,
    o.delivery_longitude,
    o.delivery_formatted_address,
    o.delivery_location_source,
    o.requested_delivery_at,
    o.delivery_notes,
    o.request_fingerprint,
    o.created_at,
    o.updated_at
"""

ORDER_ITEM_COLUMNS = """
    oi.id,
    oi.product_id,
    oi.product_slug,
    oi.product_title,
    oi.unit_price,
    oi.quantity,
    oi.line_total
"""

ORDER_PREVIEW_IMAGE_LIMIT = 3

# The first image of the product an order item points to; NULL once the product is deleted.
ORDER_ITEM_IMAGE_URL = "p.images -> 0 ->> 'url'"

# Item count and thumbnails for order lists, computed per order row without loading every item.
ORDER_PREVIEW_COLUMNS = """
    order_preview.item_count,
    order_preview.preview_image_urls
"""
ORDER_PREVIEW_JOIN = f"""
    CROSS JOIN LATERAL (
        SELECT
            coalesce(sum(oi.quantity), 0)::integer AS item_count,
            coalesce(
                (
                    array_agg({ORDER_ITEM_IMAGE_URL} ORDER BY oi.position)
                    FILTER (WHERE {ORDER_ITEM_IMAGE_URL} IS NOT NULL)
                )[1:{ORDER_PREVIEW_IMAGE_LIMIT}],
                ARRAY[]::text[]
            ) AS preview_image_urls
        FROM order_items AS oi
        LEFT JOIN products AS p ON p.id = oi.product_id
        WHERE oi.order_id = o.id
    ) AS order_preview
"""


def order_item_from_record(record: Mapping[str, object]) -> OrderItemRead:
    return OrderItemRead(
        id=cast(UUID, record["id"]),
        product_id=cast(UUID | None, record["product_id"]),
        product_slug=cast(str | None, record["product_slug"]),
        product_title=LocalizedText.model_validate(json_object(record["product_title"])),
        unit_price=cast(Decimal, record["unit_price"]),
        quantity=cast(int, record["quantity"]),
        line_total=cast(Decimal, record["line_total"]),
    )


def order_status_event_from_record(record: Mapping[str, object]) -> OrderStatusEventRead:
    return OrderStatusEventRead(
        status=OrderStatus(cast(str, record["status"])),
        created_at=cast(datetime, record["created_at"]),
    )


def preview_image_urls_from_items(item_records: Sequence[Mapping[str, object]]) -> list[str]:
    """Match ORDER_PREVIEW_JOIN for item rows from fetch_order_items, ordered by position."""
    image_urls = [
        image_url
        for record in item_records
        if (image_url := cast(str | None, record["image_url"])) is not None
    ]
    return image_urls[:ORDER_PREVIEW_IMAGE_LIMIT]


def order_summary_from_record(record: Mapping[str, object]) -> OrderSummaryRead:
    """Build an order list row; the record must include ORDER_PREVIEW_COLUMNS."""
    return _order_summary_from_record(
        record,
        item_count=cast(int, record["item_count"]),
        preview_image_urls=list(cast(Sequence[str], record["preview_image_urls"])),
    )


def _order_summary_from_record(
    record: Mapping[str, object],
    *,
    item_count: int,
    preview_image_urls: list[str],
) -> OrderSummaryRead:
    return OrderSummaryRead(
        id=cast(UUID, record["id"]),
        order_number=cast(str, record["order_number"]),
        user_id=cast(UUID, record["user_id"]),
        status=OrderStatus(cast(str, record["status"])),
        email_language=LanguageCode(cast(str, record["email_language"])),
        payment_method=PaymentMethod(cast(str, record["payment_method"])),
        payment_status=PaymentStatus(cast(str, record["payment_status"])),
        subtotal=cast(Decimal, record["subtotal"]),
        promo_code=cast(str | None, record["promo_code"]),
        discount_amount=cast(Decimal, record["discount_amount"]),
        delivery_fee=cast(Decimal, record["delivery_fee"]),
        total=cast(Decimal, record["total"]),
        currency=cast(str, record["currency"]),
        customer_first_name=cast(str | None, record["customer_first_name"]),
        customer_last_name=cast(str | None, record["customer_last_name"]),
        customer_email=cast(str, record["customer_email"]),
        contact_phone=cast(str, record["contact_phone"]),
        requested_delivery_at=cast(datetime | None, record["requested_delivery_at"]),
        created_at=cast(datetime, record["created_at"]),
        updated_at=cast(datetime, record["updated_at"]),
        item_count=item_count,
        preview_image_urls=preview_image_urls,
    )


def order_from_records(
    order_record: Mapping[str, object],
    item_records: Sequence[Mapping[str, object]],
    status_event_records: Sequence[Mapping[str, object]],
) -> OrderRead:
    summary = _order_summary_from_record(
        order_record,
        item_count=sum(cast(int, record["quantity"]) for record in item_records),
        preview_image_urls=preview_image_urls_from_items(item_records),
    )
    latitude_value = cast(Decimal | None, order_record["delivery_latitude"])
    longitude_value = cast(Decimal | None, order_record["delivery_longitude"])
    return OrderRead(
        **summary.model_dump(),
        delivery_address=DeliveryAddressSnapshot(
            country=Country(cast(str, order_record["delivery_country"])),
            region=ArmeniaRegion(cast(str, order_record["delivery_region"])),
            city=cast(str, order_record["delivery_city"]),
            street=cast(str, order_record["delivery_street"]),
            building_number=cast(str, order_record["delivery_building_number"]),
            entrance=cast(str | None, order_record["delivery_entrance"]),
            floor=cast(str | None, order_record["delivery_floor"]),
            apartment=cast(str | None, order_record["delivery_apartment"]),
            formatted_address=cast(str | None, order_record["delivery_formatted_address"]),
            location=(
                AddressLocation(
                    latitude=float(latitude_value),
                    longitude=float(longitude_value),
                )
                if latitude_value is not None and longitude_value is not None
                else None
            ),
            location_source=AddressLocationSource(
                cast(str, order_record["delivery_location_source"])
            ),
        ),
        delivery_notes=cast(str | None, order_record["delivery_notes"]),
        items=[order_item_from_record(record) for record in item_records],
        status_history=[order_status_event_from_record(record) for record in status_event_records],
    )


async def fetch_order_items(
    connection: asyncpg.Connection | asyncpg.Pool,
    order_id: UUID,
) -> Sequence[Mapping[str, object]]:
    """Return order items by position, with the current product image when available."""
    return cast(
        Sequence[Mapping[str, object]],
        await connection.fetch(
            f"""
            SELECT {ORDER_ITEM_COLUMNS}, {ORDER_ITEM_IMAGE_URL} AS image_url
            FROM order_items AS oi
            LEFT JOIN products AS p ON p.id = oi.product_id
            WHERE oi.order_id = $1
            ORDER BY oi.position
            """,
            order_id,
        ),
    )


async def fetch_order_status_events(
    connection: asyncpg.Connection | asyncpg.Pool,
    order_id: UUID,
) -> Sequence[Mapping[str, object]]:
    return cast(
        Sequence[Mapping[str, object]],
        await connection.fetch(
            """
            SELECT e.status, e.created_at
            FROM order_status_events AS e
            WHERE e.order_id = $1
            ORDER BY e.created_at, e.id
            """,
            order_id,
        ),
    )


async def list_orders(
    pool: asyncpg.Pool,
    *,
    user_id: UUID | None,
    status: OrderStatus | None,
    payment_method: PaymentMethod | None,
    page: int,
    limit: int,
) -> OrderListResponse:
    conditions: list[str] = []
    params: list[Any] = []

    if user_id is not None:
        params.append(user_id)
        conditions.append(f"o.user_id = ${len(params)}")
    if status is not None:
        params.append(status.value)
        conditions.append(f"o.status = ${len(params)}")
    if payment_method is not None:
        params.append(payment_method.value)
        conditions.append(f"o.payment_method = ${len(params)}")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    count_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(f"SELECT count(*) AS total FROM orders AS o {where_clause}", *params),
    )
    total = cast(int, count_row["total"]) if count_row is not None else 0

    params.extend([limit, page_offset(page, limit)])
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            f"""
            SELECT {ORDER_COLUMNS}, {ORDER_PREVIEW_COLUMNS}
            FROM orders AS o
            {ORDER_PREVIEW_JOIN}
            {where_clause}
            ORDER BY o.created_at DESC, o.id DESC
            LIMIT ${len(params) - 1}
            OFFSET ${len(params)}
            """,
            *params,
        ),
    )
    return OrderListResponse(
        items=[order_summary_from_record(row) for row in rows],
        total=total,
        page=page,
        limit=limit,
        total_pages=page_count(total, limit),
    )


async def _get_order(
    pool: asyncpg.Pool,
    order_id: UUID,
    user_id: UUID | None,
) -> OrderRead:
    params: list[object] = [order_id]
    user_condition = ""
    if user_id is not None:
        params.append(user_id)
        user_condition = "AND o.user_id = $2"

    order_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {ORDER_COLUMNS}
            FROM orders AS o
            WHERE o.id = $1 {user_condition}
            """,
            *params,
        ),
    )
    if order_row is None:
        raise OrderNotFoundError

    return order_from_records(
        order_row,
        await fetch_order_items(pool, order_id),
        await fetch_order_status_events(pool, order_id),
    )


async def get_user_order(pool: asyncpg.Pool, user_id: UUID, order_id: UUID) -> OrderRead:
    return await _get_order(pool, order_id, user_id)


async def get_admin_order(pool: asyncpg.Pool, order_id: UUID) -> OrderRead:
    return await _get_order(pool, order_id, None)


async def get_order_item_image_urls(pool: asyncpg.Pool, order_id: UUID) -> dict[UUID, str]:
    """Return the first current product image for each order item, when available."""
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            """
            SELECT oi.id AS item_id, p.images -> 0 ->> 'url' AS image_url
            FROM order_items AS oi
            INNER JOIN products AS p ON p.id = oi.product_id
            WHERE oi.order_id = $1
            """,
            order_id,
        ),
    )
    return {
        cast(UUID, row["item_id"]): cast(str, row["image_url"])
        for row in rows
        if row["image_url"] is not None
    }


async def update_order_status(
    pool: asyncpg.Pool,
    order_id: UUID,
    status: OrderStatus,
) -> tuple[OrderRead, bool]:
    # Record the step in the same statement as the update, and only when the status changed.
    order_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            WITH updated_order AS (
                UPDATE orders AS o
                SET status = $1
                WHERE o.id = $2 AND o.status IS DISTINCT FROM $1
                RETURNING {ORDER_COLUMNS}
            ),
            recorded_status_event AS (
                INSERT INTO order_status_events (order_id, status, created_at)
                SELECT updated_order.id, updated_order.status, updated_order.updated_at
                FROM updated_order
            )
            SELECT {ORDER_COLUMNS}
            FROM updated_order AS o
            """,
            status.value,
            order_id,
        ),
    )
    if order_row is None:
        return await get_admin_order(pool, order_id), False

    return (
        order_from_records(
            order_row,
            await fetch_order_items(pool, order_id),
            await fetch_order_status_events(pool, order_id),
        ),
        True,
    )
