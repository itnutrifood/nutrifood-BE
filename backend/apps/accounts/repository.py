from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, cast
from uuid import UUID

import asyncpg

from backend.apps.accounts.enums import FitnessGoal, Gender
from backend.apps.accounts.exceptions import (
    AccountConflictError,
    AccountProvisioningError,
    UserWriteConflictError,
)
from backend.apps.accounts.models import FirebaseIdentity
from backend.apps.accounts.schemas import UserProfileUpdate, UserRecord

USER_COLUMNS = """
    id,
    firebase_uid,
    first_name,
    last_name,
    email,
    registration_provider,
    phone,
    birth_date,
    gender,
    fitness_goal,
    avatar_url,
    is_active,
    created_at,
    updated_at
"""

USER_PROFILE_FIELDS = (
    "first_name",
    "last_name",
    "phone",
    "birth_date",
    "gender",
    "fitness_goal",
)


def user_from_record(record: Mapping[str, object]) -> UserRecord:
    gender = cast(str | None, record["gender"])
    fitness_goal = cast(str | None, record["fitness_goal"])
    return UserRecord(
        id=cast(UUID, record["id"]),
        firebase_uid=cast(str | None, record["firebase_uid"]),
        first_name=cast(str | None, record["first_name"]),
        last_name=cast(str | None, record["last_name"]),
        email=cast(str, record["email"]),
        registration_provider=cast(str, record["registration_provider"]),
        phone=cast(str | None, record["phone"]),
        birth_date=cast(date | None, record["birth_date"]),
        gender=Gender(gender) if gender is not None else None,
        fitness_goal=FitnessGoal(fitness_goal) if fitness_goal is not None else None,
        avatar_url=cast(str | None, record["avatar_url"]),
        is_active=cast(bool, record["is_active"]),
        created_at=cast(datetime, record["created_at"]),
        updated_at=cast(datetime, record["updated_at"]),
    )


async def get_user_by_firebase_uid(
    pool: asyncpg.Pool,
    uid: str,
) -> UserRecord | None:
    record = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {USER_COLUMNS}
            FROM users
            WHERE firebase_uid = $1
            """,
            uid,
        ),
    )
    return user_from_record(record) if record is not None else None


async def get_user_by_email(pool: asyncpg.Pool, email: str) -> UserRecord | None:
    record = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {USER_COLUMNS}
            FROM users
            WHERE email = $1
            """,
            email,
        ),
    )
    return user_from_record(record) if record is not None else None


async def link_legacy_user(
    pool: asyncpg.Pool,
    user: UserRecord,
    identity: FirebaseIdentity,
) -> UserRecord:
    try:
        record = cast(
            Mapping[str, object] | None,
            await pool.fetchrow(
                f"""
                UPDATE users
                SET firebase_uid = $2,
                    first_name = COALESCE(first_name, $3),
                    last_name = COALESCE(last_name, $4),
                    last_login_at = now()
                WHERE id = $1 AND firebase_uid IS NULL
                RETURNING {USER_COLUMNS}
                """,
                user.id,
                identity.uid,
                identity.first_name,
                identity.last_name,
            ),
        )
    except asyncpg.UniqueViolationError:
        raise AccountConflictError("Firebase account is already linked") from None

    if record is None:
        raise AccountConflictError("Account linking conflict")
    return user_from_record(record)


async def create_user(
    pool: asyncpg.Pool,
    identity: FirebaseIdentity,
) -> UserRecord:
    try:
        record = cast(
            Mapping[str, object] | None,
            await pool.fetchrow(
                f"""
                INSERT INTO users (
                    firebase_uid,
                    first_name,
                    last_name,
                    email,
                    registration_provider,
                    password_hash,
                    last_login_at
                )
                VALUES ($1, $2, $3, $4, $5, NULL, now())
                RETURNING {USER_COLUMNS}
                """,
                identity.uid,
                identity.first_name,
                identity.last_name,
                identity.email,
                identity.sign_in_provider,
            ),
        )
    except asyncpg.UniqueViolationError:
        raise UserWriteConflictError from None

    if record is None:
        raise AccountProvisioningError("Could not create user")
    return user_from_record(record)


async def sync_user_profile(
    pool: asyncpg.Pool,
    user: UserRecord,
    identity: FirebaseIdentity,
) -> UserRecord:
    try:
        record = cast(
            Mapping[str, object] | None,
            await pool.fetchrow(
                f"""
                UPDATE users
                SET email = $2::varchar,
                    first_name = COALESCE(first_name, $3::varchar),
                    last_name = COALESCE(last_name, $4::varchar)
                WHERE id = $1
                  AND (
                      email IS DISTINCT FROM $2::varchar
                      OR (first_name IS NULL AND $3::varchar IS NOT NULL)
                      OR (last_name IS NULL AND $4::varchar IS NOT NULL)
                  )
                RETURNING {USER_COLUMNS}
                """,
                user.id,
                identity.email,
                identity.first_name,
                identity.last_name,
            ),
        )
    except asyncpg.UniqueViolationError:
        raise AccountConflictError("Email is already linked to another Firebase account") from None

    return user_from_record(record) if record is not None else user


def _profile_value(payload: UserProfileUpdate, field_name: str) -> object:
    value: object = getattr(payload, field_name)
    if isinstance(value, Gender | FitnessGoal):
        return value.value
    return value


async def update_user_profile(
    pool: asyncpg.Pool,
    user_id: UUID,
    payload: UserProfileUpdate,
) -> UserRecord:
    fields = [
        field_name for field_name in USER_PROFILE_FIELDS if field_name in payload.model_fields_set
    ]
    if not fields:
        raise ValueError("At least one profile field must be provided")

    params: list[Any] = [_profile_value(payload, field_name) for field_name in fields]
    assignments = [f"{field_name} = ${index}" for index, field_name in enumerate(fields, start=1)]
    params.append(user_id)

    record = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            UPDATE users
            SET {", ".join(assignments)}
            WHERE id = ${len(params)}
            RETURNING {USER_COLUMNS}
            """,
            *params,
        ),
    )
    if record is None:
        raise RuntimeError("User profile update did not return a row")
    return user_from_record(record)


async def set_user_avatar_url(
    pool: asyncpg.Pool,
    user_id: UUID,
    avatar_url: str,
) -> tuple[UserRecord, str | None]:
    """Set the avatar URL and return the updated user with the URL it replaced."""
    # Locking the row first makes concurrent avatar changes each see the URL they replace.
    record = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            UPDATE users
            SET avatar_url = $2
            FROM (
                SELECT id AS previous_user_id, avatar_url AS previous_avatar_url
                FROM users
                WHERE id = $1
                FOR UPDATE
            ) AS previous
            WHERE users.id = previous.previous_user_id
            RETURNING {USER_COLUMNS}, previous.previous_avatar_url
            """,
            user_id,
            avatar_url,
        ),
    )
    if record is None:
        raise RuntimeError("User avatar update did not return a row")
    return user_from_record(record), cast(str | None, record["previous_avatar_url"])


async def clear_user_avatar_url(pool: asyncpg.Pool, user_id: UUID) -> str | None:
    """Clear the avatar URL and return the URL that was removed, if there was one."""
    previous_avatar_url = await pool.fetchval(
        """
        UPDATE users
        SET avatar_url = NULL
        FROM (
            SELECT id AS previous_user_id, avatar_url AS previous_avatar_url
            FROM users
            WHERE id = $1 AND avatar_url IS NOT NULL
            FOR UPDATE
        ) AS previous
        WHERE users.id = previous.previous_user_id
        RETURNING previous.previous_avatar_url
        """,
        user_id,
    )
    return cast(str | None, previous_avatar_url)
