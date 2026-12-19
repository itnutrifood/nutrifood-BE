from fastapi import APIRouter, Depends

from backend.apps.admin.auth_routers import router as auth_router
from backend.apps.admin.dependencies import admin_auth
from backend.apps.assets.admin_routers import router as assets_router
from backend.apps.categories.admin_routers import router as categories_router
from backend.apps.contacts.admin_routers import router as contact_messages_router
from backend.apps.faqs.admin_routers import router as faqs_router
from backend.apps.ingredients.admin_routers import router as ingredients_router
from backend.apps.newsletters.admin_routers import router as newsletters_router
from backend.apps.open_positions.admin_routers import router as open_positions_router
from backend.apps.orders.admin_routers import router as orders_router
from backend.apps.products.admin_routers import router as products_router
from backend.apps.promotions.admin_routers import router as promo_codes_router
from backend.apps.reviews.admin_routers import router as reviews_router
from backend.apps.subscriptions.admin_routers import router as subscriptions_router
from backend.apps.testimonials.admin_routers import router as testimonials_router

router = APIRouter()
protected_router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(admin_auth)],
)


@protected_router.get("")
async def read_admin_status() -> dict[str, str]:
    return {"module": "admin", "status": "ready"}


protected_router.include_router(categories_router)
protected_router.include_router(assets_router)
protected_router.include_router(contact_messages_router)
protected_router.include_router(faqs_router)
protected_router.include_router(ingredients_router)
protected_router.include_router(newsletters_router)
protected_router.include_router(open_positions_router)
protected_router.include_router(orders_router)
protected_router.include_router(products_router)
protected_router.include_router(reviews_router)
protected_router.include_router(promo_codes_router)
protected_router.include_router(subscriptions_router)
protected_router.include_router(testimonials_router)

router.include_router(auth_router, prefix="/admin")
router.include_router(protected_router)
