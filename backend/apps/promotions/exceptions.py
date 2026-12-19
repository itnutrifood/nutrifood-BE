from decimal import Decimal
from typing import ClassVar


class PromoCodeNotFoundError(Exception):
    """An admin request named a promo code ID that does not exist."""


class DuplicatePromoCodeError(Exception):
    pass


class PromoCodeDeleteConflictError(Exception):
    pass


class InvalidPromoCodeSettingsError(Exception):
    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


class PromoCodeRejectedError(Exception):
    """A customer's promo code cannot be applied; `code` is stable for clients to branch on."""

    code: ClassVar[str]
    message: ClassVar[str]

    def __init__(self) -> None:
        super().__init__(self.message)

    def detail(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


class UnknownPromoCodeError(PromoCodeRejectedError):
    code = "promo_code_not_found"
    message = "Promo code not found"


class InactivePromoCodeError(PromoCodeRejectedError):
    code = "promo_code_inactive"
    message = "This promo code is no longer active"


class PromoCodeNotStartedError(PromoCodeRejectedError):
    code = "promo_code_not_started"
    message = "This promo code is not active yet"


class PromoCodeExpiredError(PromoCodeRejectedError):
    code = "promo_code_expired"
    message = "This promo code has expired"


class PromoCodeMinSubtotalNotMetError(PromoCodeRejectedError):
    code = "promo_code_min_subtotal_not_met"
    message = "The cart subtotal is below the minimum for this promo code"

    def __init__(self, min_subtotal: Decimal) -> None:
        self.min_subtotal = min_subtotal
        super().__init__()

    def detail(self) -> dict[str, str]:
        return {**super().detail(), "min_subtotal": str(self.min_subtotal)}


class PromoCodeLimitReachedError(PromoCodeRejectedError):
    code = "promo_code_limit_reached"
    message = "This promo code has reached its usage limit"


class PromoCodeUserLimitReachedError(PromoCodeRejectedError):
    code = "promo_code_user_limit_reached"
    message = "You have already used this promo code the maximum number of times"


class EmptyCartPromoCodeError(PromoCodeRejectedError):
    code = "cart_empty"
    message = "Add items to your cart before applying a promo code"
