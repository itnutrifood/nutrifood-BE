from fastapi import APIRouter

from backend.apps.accounts.auth_routers import router as auth_router
from backend.apps.accounts.avatar_routers import router as avatar_router
from backend.apps.accounts.dependencies import RequireAuth
from backend.apps.accounts.schemas import UserProfileUpdate, UserRead
from backend.apps.accounts.service import update_current_user_profile
from backend.config.database import DbPool

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("/me", response_model=UserRead)
async def read_current_user(current_user: RequireAuth) -> UserRead:
    return UserRead.model_validate(current_user, from_attributes=True)


@router.patch("/me", response_model=UserRead)
async def update_current_user(
    payload: UserProfileUpdate,
    current_user: RequireAuth,
    pool: DbPool,
) -> UserRead:
    return await update_current_user_profile(pool, current_user.id, payload)


router.include_router(auth_router, prefix="/auth")
router.include_router(avatar_router, prefix="/me/avatar")
