"""
Investing Companion API
Main FastAPI application entry point
"""

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.core.access_log import install_access_log_filter
from app.core.api_token_access import ApiTokenRouteGuardMiddleware
from app.core.config import settings as app_settings
from app.core.dependencies import require_auth_for_detailed_health
from app.core.http_client_log import set_http_client_log_level
from app.core.middleware import SecurityHeadersMiddleware
from app.core.query_text import refuse_nul_in_query, validation_error_handler

# Here, not in a startup hook: every uvicorn process that serves (each worker,
# and the one --reload starts) sets up its logging, then imports this module,
# and only then listens.
install_access_log_filter()
set_http_client_log_level()

app = FastAPI(
    title="Investing Companion API",
    description="Self-hosted investing companion with analysis, watchlists, and alerts",
    version="0.1.0",  # x-release-please-version
    docs_url="/docs" if app_settings.ENVIRONMENT != "production" else None,
    redoc_url="/redoc" if app_settings.ENVIRONMENT != "production" else None,
    # On the app, so that every route has it, also one added later.
    dependencies=[Depends(refuse_nul_in_query)],
)
app.add_exception_handler(RequestValidationError, validation_error_handler)

# API-token route guard (innermost): an API token reaches only the allow-listed
# routes in app/core/api_token_access.py; everything else is 403. Added first
# so its refusals still pass through the security-headers and CORS layers.
app.add_middleware(ApiTokenRouteGuardMiddleware)

# Security headers middleware (outermost - runs first on response)
app.add_middleware(SecurityHeadersMiddleware)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check(
    detailed: bool = False,
    _auth: None = Depends(require_auth_for_detailed_health),
):
    """Health check endpoint for container orchestration.

    Basic check returns just status (public liveness). ``?detailed=true`` runs
    DB/Redis/Celery checks and leaks infra state, so it requires a valid bearer
    token (see require_auth_for_detailed_health).
    """
    import time

    start = time.time()
    response = {
        "status": "healthy",
        "version": "0.1.0",  # x-release-please-version
        "environment": app_settings.ENVIRONMENT,
    }

    if detailed:
        checks = {}

        # Database check
        try:
            from app.db.session import AsyncSessionLocal
            from sqlalchemy import text

            async with AsyncSessionLocal() as db:
                await db.execute(text("SELECT 1"))
            checks["database"] = {"status": "ok"}
        except Exception as e:
            checks["database"] = {"status": "error", "message": str(e)}
            response["status"] = "degraded"

        # Redis check
        try:
            import redis.asyncio as redis

            r = redis.from_url(app_settings.REDIS_URL)
            await r.ping()
            await r.aclose()
            checks["redis"] = {"status": "ok"}
        except Exception as e:
            checks["redis"] = {"status": "error", "message": str(e)}
            response["status"] = "degraded"

        # Celery worker check
        try:
            import asyncio
            from app.tasks.celery_app import celery_app

            loop = asyncio.get_event_loop()
            ping_result = await asyncio.wait_for(
                loop.run_in_executor(None, lambda: celery_app.control.inspect().ping()),
                timeout=3.0,
            )
            if ping_result:
                checks["celery"] = {
                    "status": "ok",
                    "workers": len(ping_result),
                }
            else:
                checks["celery"] = {
                    "status": "error",
                    "message": "No workers responded",
                }
                response["status"] = "degraded"
        except Exception as e:
            checks["celery"] = {"status": "error", "message": str(e)}
            response["status"] = "degraded"

        response["checks"] = checks
        response["response_time_ms"] = round((time.time() - start) * 1000, 2)

    return response


@app.get("/")
async def root():
    """API root - redirect to docs in development"""
    return {
        "message": "Investing Companion API",
        "docs": "/docs",
        "health": "/health",
    }


# Include routers
from app.api.v1.endpoints import (  # noqa: E402
    account,
    ai,
    alert,
    auth,
    cash,
    change,
    dashboard,
    equity,
    event,
    export,
    lesson,
    market,
    news,
    ratio,
    schwab,
    settings,
    trade,
    trigger,
    watchlist,
)

app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(account.router, prefix="/api/v1/accounts", tags=["accounts"])
app.include_router(equity.router, prefix="/api/v1/equity", tags=["equity"])
app.include_router(watchlist.router, prefix="/api/v1/watchlists", tags=["watchlists"])
app.include_router(trade.router, prefix="/api/v1/trades", tags=["trades"])
app.include_router(cash.router, prefix="/api/v1/cash", tags=["cash"])
app.include_router(event.router, prefix="/api/v1/events", tags=["events"])
app.include_router(market.router, prefix="/api/v1", tags=["market"])
app.include_router(news.router, prefix="/api/v1/news", tags=["news"])
app.include_router(ratio.router, prefix="/api/v1", tags=["ratios"])
app.include_router(ai.router, prefix="/api/v1", tags=["ai"])
app.include_router(alert.router, prefix="/api/v1", tags=["alerts"])
app.include_router(schwab.router, prefix="/api/v1/schwab", tags=["schwab"])
app.include_router(settings.router, prefix="/api/v1/settings", tags=["settings"])
app.include_router(export.router, prefix="/api/v1/export", tags=["export"])
app.include_router(trigger.router, prefix="/api/v1/triggers", tags=["triggers"])
app.include_router(lesson.router, prefix="/api/v1/lessons", tags=["lessons"])
app.include_router(dashboard.router, prefix="/api/v1/dashboard", tags=["dashboard"])
app.include_router(change.router, prefix="/api/v1/changes", tags=["changes"])
