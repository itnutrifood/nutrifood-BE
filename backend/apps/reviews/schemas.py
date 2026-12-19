from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from backend.apps.common.pagination import Page
from backend.apps.products.schemas import LocalizedText
from backend.apps.reviews.enums import ReviewStatus

MAX_REVIEW_COMMENT_LENGTH = 2000

ReviewRating = Annotated[int, Field(ge=1, le=5)]
ReviewComment = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_REVIEW_COMMENT_LENGTH),
]


class ProductReviewUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: ReviewRating
    comment: ReviewComment | None = None

    @field_validator("comment", mode="before")
    @classmethod
    def blank_comment_is_none(cls, value: object) -> object:
        # An empty text box means "no comment", not an invalid one.
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ProductReviewRecord(BaseModel):
    """A stored review joined with its author's name."""

    id: UUID
    product_id: UUID
    user_id: UUID
    rating: int
    comment: str | None
    status: ReviewStatus
    author_first_name: str | None
    author_last_name: str | None
    created_at: datetime
    updated_at: datetime


class AdminProductReviewRecord(ProductReviewRecord):
    author_email: str
    product_slug: str | None
    product_title: LocalizedText


class ProductReviewEligibility(BaseModel):
    product_exists: bool
    can_review: bool


class PublicProductReviewRead(BaseModel):
    id: UUID
    rating: int
    comment: str | None
    author_name: str
    created_at: datetime
    updated_at: datetime


class OwnProductReviewRead(PublicProductReviewRead):
    status: ReviewStatus


class MyProductReviewRead(BaseModel):
    """The current user's review of a product and whether they may write or edit one."""

    can_review: bool
    review: OwnProductReviewRead | None


class AdminReviewProductRead(BaseModel):
    id: UUID
    slug: str | None
    title: LocalizedText


class AdminReviewerRead(BaseModel):
    id: UUID
    first_name: str | None
    last_name: str | None
    email: str


class AdminProductReviewRead(BaseModel):
    id: UUID
    rating: int
    comment: str | None
    status: ReviewStatus
    author_name: str
    product: AdminReviewProductRead
    reviewer: AdminReviewerRead
    created_at: datetime
    updated_at: datetime


class AdminProductReviewListResponse(Page[AdminProductReviewRead]):
    pass


class AdminProductReviewStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ReviewStatus
