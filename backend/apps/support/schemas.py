from pydantic import BaseModel


class SupportContactRead(BaseModel):
    phone: str | None
    email: str | None
    hours: str | None
