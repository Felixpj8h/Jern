"""Jern API. Builds the FastAPI app that `uvicorn app.main:app` serves.

Where the code lives:
- api/        HTTP routes, one module per area
- domain/     rules shared by routes, the Coach tools, and the public demo
- models.py   database tables; schemas.py request bodies; serializers.py responses
- auth.py     sign-in, browser sessions, rate limits, and the request middleware
- config.py   environment settings; database.py the connection and sessions
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config
from .api import account, bodyweight, calendar, coach, dashboard, dev_data, exercises, progress, routines, workouts
from .auth import require_google_auth
from .demo import router as demo_router
from .dev_schema import upgrade_local_database
from .domain import catalogue
from .health import router as health_router


def startup():
    """Check production settings, or bring the local SQLite database up to date, then refresh the exercise catalogue."""
    if config.APP_ENV == "production":
        config.check_production_origins()
        if not getattr(app.state, "disable_catalogue_refresh", False):
            catalogue.start_catalogue_refresh_background()
        return
    upgrade_local_database()
    if not getattr(app.state, "disable_catalogue_refresh", False):
        catalogue.start_catalogue_refresh_background()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    startup()
    yield


app = FastAPI(
    title="Jern API",
    version="1.0.0",
    docs_url="/docs" if config.DOCS_ENABLED else None,
    redoc_url="/redoc" if config.DOCS_ENABLED else None,
    openapi_url="/openapi.json" if config.DOCS_ENABLED else None,
    lifespan=lifespan,
)
# Order matters: middleware added later wraps earlier middleware, so CORS runs first.
app.middleware("http")(require_google_auth)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.configured_origins,
    allow_origin_regex=config.development_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Jern-Today"],
)


# Routers are included in this order so routes match exactly as before the split;
# for example, /api/v1/workouts/active must come before /api/v1/workouts/{workout_id}.
for router in (
    account.router, coach.router, exercises.router, routines.router, workouts.router, calendar.router,
    progress.router, bodyweight.router, dashboard.router, dev_data.router, demo_router, health_router,
):
    app.include_router(router)
