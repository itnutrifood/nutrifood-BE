from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from backend.apps.common.enums import ContactMessageStatus
from backend.apps.common.pagination import Page
from backend.apps.contacts.enums import ContactMessageTopic

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]
Company = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Phone = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=9,
        max_length=16,
        pattern=r"^\+[1-9][0-9]{7,14}$",
    ),
]


class ContactMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    email: EmailStr = Field(max_length=320)
    subject: Subject
    message: Message
    topic: ContactMessageTopic = ContactMessageTopic.GENERAL
    company: Company | None = None
    phone: Phone | None = None


class ContactMessageRead(BaseModel):
    id: UUID
    name: str
    email: str
    subject: str
    message: str
    topic: ContactMessageTopic
    company: str | None
    phone: str | None
    status: ContactMessageStatus
    created_at: datetime
    updated_at: datetime


class ContactMessageListResponse(Page[ContactMessageRead]):
    pass


class ContactMessageStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ContactMessageStatus
