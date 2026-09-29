from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from backend.apps.common.pagination import Page


class NewsletterSubscribe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)


class NewsletterSubscriberRead(BaseModel):
    id: UUID
    email: str
    created_at: datetime


class NewsletterSubscriberListResponse(Page[NewsletterSubscriberRead]):
    pass
