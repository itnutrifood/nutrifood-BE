from backend.apps.subscriptions.exceptions import SubscriptionPlanNotFoundError


class TestimonialNotFoundError(Exception):
    pass


class TestimonialSubscriptionPlanNotFoundError(SubscriptionPlanNotFoundError):
    """The subscription plan linked to a testimonial does not exist.

    Subclassing ``SubscriptionPlanNotFoundError`` reuses its registered handler,
    so the API responds with 404 ``{"detail": "Subscription plan not found"}``.
    """
