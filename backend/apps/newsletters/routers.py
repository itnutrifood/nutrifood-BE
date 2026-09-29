from fastapi import APIRouter, Response
from fastapi import status as http_status

from backend.apps.newsletters import repository
from backend.apps.newsletters.schemas import NewsletterSubscribe
from backend.config.database import DbPool

router = APIRouter(prefix="/newsletters", tags=["newsletters"])


@router.post("/subscribe", status_code=http_status.HTTP_204_NO_CONTENT)
async def subscribe_to_newsletter(payload: NewsletterSubscribe, pool: DbPool) -> Response:
    await repository.subscribe(pool, str(payload.email))
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
