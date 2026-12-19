from typing import Annotated

from fastapi import APIRouter, Depends

from backend.apps.support.schemas import SupportContactRead
from backend.apps.support.service import get_support_contact
from backend.config.settings import Settings, get_settings

router = APIRouter(prefix="/support", tags=["support"])


@router.get("", response_model=SupportContactRead)
async def read_support_contact(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SupportContactRead:
    return get_support_contact(settings)
