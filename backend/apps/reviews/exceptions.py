class ProductReviewNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Review not found")


class ProductReviewNotEligibleError(Exception):
    """The user has no delivered order that contains the product."""

    code = "review_not_eligible"

    def __init__(self) -> None:
        super().__init__(
            "Only customers with a delivered order containing this product can review it"
        )
