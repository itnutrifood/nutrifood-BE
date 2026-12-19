from datetime import UTC, date, datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.apps.accounts.enums import FitnessGoal, Gender

MIN_BIRTH_DATE = date(1900, 1, 1)

PersonName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
]
PhoneNumber = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=9,
        max_length=16,
        pattern=r"^\+[1-9][0-9]{7,14}$",
    ),
]


class UserRead(BaseModel):
    id: UUID
    first_name: str | None
    last_name: str | None
    email: EmailStr
    registration_provider: str
    phone: str | None = None
    birth_date: date | None = None
    gender: Gender | None = None
    fitness_goal: FitnessGoal | None = None
    avatar_url: str | None = None
    created_at: datetime
    updated_at: datetime


class UserIdentity(UserRead):
    firebase_uid: str
    sign_in_provider: str
    roles: frozenset[str]


class UserRecord(UserRead):
    firebase_uid: str | None
    is_active: bool


class UserProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: PersonName | None = None
    last_name: PersonName | None = None
    phone: PhoneNumber | None = None
    birth_date: date | None = None
    gender: Gender | None = None
    fitness_goal: FitnessGoal | None = None

    @field_validator("birth_date")
    @classmethod
    def validate_birth_date(cls, value: date | None) -> date | None:
        if value is None:
            return None
        if value < MIN_BIRTH_DATE:
            raise ValueError(f"birth_date cannot be before {MIN_BIRTH_DATE.isoformat()}")
        if value > datetime.now(UTC).date():
            raise ValueError("birth_date cannot be in the future")
        return value

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")

        non_nullable_fields = {"first_name", "last_name"}
        for field_name in sorted(self.model_fields_set.intersection(non_nullable_fields)):
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        return self
