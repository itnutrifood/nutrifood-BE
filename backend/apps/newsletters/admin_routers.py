from typing import Annotated

from fastapi import APIRouter, Query

from backend.apps.newsletters import repository
from backend.apps.newsletters.schemas import NewsletterSubscriberListResponse
from backend.config.database import DbPool

router = APIRouter(prefix="/newsletters", tags=["admin:newsletters"])


@router.get("/subscribers", response_model=NewsletterSubscriberListResponse)
async def list_newsletter_subscribers(
    pool: DbPool,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> NewsletterSubscriberListResponse:
    return await repository.list_subscribers(pool, page, limit)
