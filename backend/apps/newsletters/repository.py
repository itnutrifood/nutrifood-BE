from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import cast
from uuid import UUID

import asyncpg

from backend.apps.common.pagination import page_count, page_offset
from backend.apps.newsletters.schemas import (
    NewsletterSubscriberListResponse,
    NewsletterSubscriberRead,
)


async def subscribe(pool: asyncpg.Pool, email: str) -> None:
    await pool.execute(
        """
        INSERT INTO newsletter_subscribers (email)
        VALUES ($1)
        ON CONFLICT (email) DO NOTHING
        """,
        email.lower(),
    )


async def list_subscribers(
    pool: asyncpg.Pool, page: int, limit: int
) -> NewsletterSubscriberListResponse:
    count_row = cast(
        Mapping[str, object] | None,
        await pool.fetchrow("SELECT count(*) AS total FROM newsletter_subscribers"),
    )
    total = cast(int, count_row["total"]) if count_row is not None else 0
    rows = cast(
        Sequence[Mapping[str, object]],
        await pool.fetch(
            """
            SELECT id, email, created_at
            FROM newsletter_subscribers
            ORDER BY created_at DESC, id DESC
            LIMIT $1 OFFSET $2
            """,
            limit,
            page_offset(page, limit),
        ),
    )
    return NewsletterSubscriberListResponse(
        items=[
            NewsletterSubscriberRead(
                id=cast(UUID, row["id"]),
                email=cast(str, row["email"]),
                created_at=cast(datetime, row["created_at"]),
            )
            for row in rows
        ],
        total=total,
        page=page,
        limit=limit,
        total_pages=page_count(total, limit),
    )
