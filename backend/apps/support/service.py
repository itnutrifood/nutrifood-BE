from backend.apps.support.schemas import SupportContactRead
from backend.config.settings import Settings


def _optional_value(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def get_support_contact(settings: Settings) -> SupportContactRead:
    return SupportContactRead(
        phone=_optional_value(settings.support_phone),
        email=_optional_value(settings.support_email),
        hours=_optional_value(settings.support_hours),
    )
