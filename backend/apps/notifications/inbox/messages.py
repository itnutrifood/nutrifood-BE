"""Localized inbox and push copy for order events."""

from uuid import UUID

from backend.apps.common.enums import LanguageCode, OrderStatus
from backend.apps.notifications.inbox.schemas import UserNotificationCreate, UserNotificationKind

# Each entry is (title, body); "{number}" is replaced with the order number.
LocalizedCopy = dict[LanguageCode, tuple[str, str]]

ORDER_PLACED_COPY: LocalizedCopy = {
    LanguageCode.HY_AM: ("Պատվերն ընդունվել է", "Ձեր #{number} պատվերն ընդունվել է։"),
    LanguageCode.EN_US: ("Order received", "We've received your order #{number}."),
    LanguageCode.RU_RU: ("Заказ принят", "Ваш заказ №{number} принят."),
}

ORDER_STATUS_COPY: dict[OrderStatus, LocalizedCopy] = {
    OrderStatus.PENDING: {
        LanguageCode.HY_AM: (
            "Պատվերը սպասում է հաստատման",
            "Ձեր #{number} պատվերը սպասում է հաստատման։",
        ),
        LanguageCode.EN_US: ("Order pending", "Your order #{number} is awaiting confirmation."),
        LanguageCode.RU_RU: (
            "Заказ ожидает подтверждения",
            "Ваш заказ №{number} ожидает подтверждения.",
        ),
    },
    OrderStatus.CONFIRMED: {
        LanguageCode.HY_AM: ("Պատվերը հաստատվել է", "Ձեր #{number} պատվերը հաստատվել է։"),
        LanguageCode.EN_US: ("Order confirmed", "Your order #{number} has been confirmed."),
        LanguageCode.RU_RU: ("Заказ подтверждён", "Ваш заказ №{number} подтверждён."),
    },
    OrderStatus.PREPARING: {
        LanguageCode.HY_AM: (
            "Պատրաստում ենք Ձեր պատվերը",
            "Արդեն պատրաստում ենք Ձեր #{number} պատվերը։",
        ),
        LanguageCode.EN_US: (
            "We're preparing your order",
            "Your order #{number} is being prepared.",
        ),
        LanguageCode.RU_RU: ("Готовим ваш заказ", "Мы уже готовим ваш заказ №{number}."),
    },
    OrderStatus.READY_FOR_DELIVERY: {
        LanguageCode.HY_AM: (
            "Պատվերը պատրաստ է",
            "Ձեր #{number} պատվերը պատրաստ է և շուտով կհանձնվի առաքման։",
        ),
        LanguageCode.EN_US: (
            "Order ready",
            "Your order #{number} is ready and will be on its way soon.",
        ),
        LanguageCode.RU_RU: (
            "Заказ готов",
            "Ваш заказ №{number} готов и скоро будет передан в доставку.",
        ),
    },
    OrderStatus.OUT_FOR_DELIVERY: {
        LanguageCode.HY_AM: ("Պատվերը ճանապարհին է", "Ձեր #{number} պատվերը ճանապարհին է։"),
        LanguageCode.EN_US: ("Order on its way", "Your order #{number} is out for delivery."),
        LanguageCode.RU_RU: ("Заказ в пути", "Ваш заказ №{number} уже в пути."),
    },
    OrderStatus.DELIVERED: {
        LanguageCode.HY_AM: (
            "Պատվերն առաքվել է",
            "Ձեր #{number} պատվերն առաքվել է։ Բարի ախորժակ։",
        ),
        LanguageCode.EN_US: (
            "Order delivered",
            "Your order #{number} has been delivered. Enjoy your meal!",
        ),
        LanguageCode.RU_RU: (
            "Заказ доставлен",
            "Ваш заказ №{number} доставлен. Приятного аппетита!",
        ),
    },
    OrderStatus.CANCELLED: {
        LanguageCode.HY_AM: ("Պատվերը չեղարկվել է", "Ձեր #{number} պատվերը չեղարկվել է։"),
        LanguageCode.EN_US: ("Order cancelled", "Your order #{number} has been cancelled."),
        LanguageCode.RU_RU: ("Заказ отменён", "Ваш заказ №{number} отменён."),
    },
}


def _order_notification(
    kind: UserNotificationKind,
    copy: LocalizedCopy,
    order_id: UUID,
    order_number: str,
    status: OrderStatus,
) -> UserNotificationCreate:
    return UserNotificationCreate(
        kind=kind,
        title={language.value: title for language, (title, _body) in copy.items()},
        body={
            language.value: body.format(number=order_number)
            for language, (_title, body) in copy.items()
        },
        data={
            "order_id": str(order_id),
            "order_number": order_number,
            "status": status.value,
        },
    )


def order_placed_notification(
    order_id: UUID,
    order_number: str,
    status: OrderStatus,
) -> UserNotificationCreate:
    return _order_notification(
        UserNotificationKind.ORDER_PLACED,
        ORDER_PLACED_COPY,
        order_id,
        order_number,
        status,
    )


def order_status_notification(
    order_id: UUID,
    order_number: str,
    status: OrderStatus,
) -> UserNotificationCreate:
    return _order_notification(
        UserNotificationKind.ORDER_STATUS_CHANGED,
        ORDER_STATUS_COPY[status],
        order_id,
        order_number,
        status,
    )
