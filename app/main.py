from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import redis.asyncio as aioredis
from sqlalchemy import text

from app.admin.router import admin_router
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.core.exceptions import register_exception_handlers
from app.core.middleware import SecurityHardeningMiddleware
from app.platform.router import platform_router
from app.public.jobs_router import router as public_jobs_router
from app.shared.models.billing import seed_default_billing_plans
from app.shared.rbac.seeder import seed_initial_super_admin
from app.webhooks.cashfree import router as cashfree_webhook_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncSessionLocal() as db:
        await seed_initial_super_admin(db)
        await seed_default_billing_plans(db)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    docs_url="/docs" if settings.APP_ENV != "production" else None,
    redoc_url="/redoc" if settings.APP_ENV != "production" else None,
    openapi_url=f"{settings.API_V1_PREFIX}/openapi.json" if settings.APP_ENV != "production" else None,
    lifespan=lifespan,
)

register_exception_handlers(app)

app.add_middleware(
    SecurityHardeningMiddleware,
    global_rpm=120,
    auth_rpm=20,
)

# Outermost middleware so preflight OPTIONS and error responses always receive CORS headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=r"^https://works24-frontend(-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-CV-Generations-Used",
        "X-CV-Generations-Limit",
        "X-CV-Generations-Remaining",
    ],
)

app.include_router(admin_router, prefix=settings.API_V1_PREFIX)
app.include_router(platform_router, prefix=settings.API_V1_PREFIX)
app.include_router(public_jobs_router, prefix=settings.API_V1_PREFIX)
app.include_router(cashfree_webhook_router, prefix=settings.API_V1_PREFIX)


@app.get("/health", tags=["System"])
async def health_check():
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))

    r = aioredis.from_url(settings.REDIS_URL)
    await r.ping()
    await r.aclose()

    return {"status": "healthy", "database": "connected", "redis": "connected"}