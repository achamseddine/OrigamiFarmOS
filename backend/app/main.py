"""Origami FarmOS API — FastAPI application entry point.

Run locally with:  uvicorn app.main:app --reload
See backend/README.md for full setup instructions.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.v1 import (
    documents,
    intelligence,
    lab,
    personnel,
    agriculture,
    approvals,
    animals,
    auth,
    employees,
    farms,
    feed,
    emergency,
    feed_performance,
    pharmacy,
    feeding,
    finance,
    health,
    health_cases,
    livestock,
    platform,
    procurement,
    silage,
    maintenance,
    animal_photos,
    modules,
    nutrition,
    mouneh,
    notifications,
    observations,
    priorities,
    production,
    recommendations,
    reports,
    reproduction,
    sales,
    sync,
    tasks,
    users,
    visits,
)
from app.core import scheduler
from app import web_client
from app.core.config import get_settings
from app.core.duplicates import PossibleDuplicate
from app.core.idempotency import IdempotencyMiddleware
from app.services.feed_inventory_service import FeedError
from app.db.base import Base, engine
from app.domain import feed_models  # noqa: F401 - ensures the feed architecture's tables are registered on Base.metadata
from app.domain import pharmacy_models  # noqa: F401 - medicine products, inventory lots, pharmacy policies and alerts
from app.domain import emergency_models  # noqa: F401 - emergency protocols, assessments and runs
from app.domain import platform_models  # noqa: F401 - units of measure, assets, notification routes, scheduled job runs
from app.domain import health_models  # noqa: F401 - health cases, diagnoses, treatment plans, conditions, weight records
from app.domain import procurement_models  # noqa: F401 - purchase requisitions and approvals
from app.domain import approval_models  # noqa: F401 - employee mixes and corrections waiting for the manager
from app.domain import milk_models  # noqa: F401 - milk sales and the milk tank
from app.domain import finance_models  # noqa: F401 - exchange rates (USD / LBP)
from app.domain import mouneh_models  # noqa: F401 - ensures Mouneh tables are registered on Base.metadata
from app.domain import visits_models  # noqa: F401 - ensures Visits tables are registered on Base.metadata
from app.domain import livestock_models  # noqa: F401 - species / capability / identifier tables
from app.domain import reproduction_models  # noqa: F401 - breeding, pregnancy, birth, lactation, incubation

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Dev/demo convenience: create tables if they don't exist yet. Real
    # deployments use the Alembic migrations in database/migrations/.
    Base.metadata.create_all(bind=engine)
    # The daily feed-performance cycle, pharmacy scan and reassessment
    # check (app/core/scheduler.py). Off when FARMOS_SCHEDULER=false.
    task = scheduler.start()
    try:
        yield
    finally:
        if task is not None:
            task.cancel()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "Offline-first, tablet-first farm operating system API for Origami Farms. "
        "See CONSTITUTION.md and product/MVP_SCOPE.md in the repository root for the "
        "product principles this API enforces (evidence-based recommendations, "
        "worker-observes/manager-decides separation, event-sourced history)."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Writes a tablet queued while offline are replayed when it gets back in
# range. If the original attempt already committed and only its response
# was lost, the replay must return that response rather than record the
# work twice — see app/core/idempotency.py.
app.add_middleware(IdempotencyMiddleware)


@app.get("/", tags=["meta"])
def root(request: Request) -> dict:
    # A person opening the farm server's address in a browser gets the app;
    # a client asking for JSON (health checks, scripts) gets this summary.
    if web_client.web_dir() is not None and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse(web_client.WEB_PREFIX + "/", status_code=307)
    out = {"name": settings.app_name, "status": "ok", "docs": "/docs"}
    if web_client.web_dir() is not None:
        # The browser version of the app, served beside the API (ADR-004).
        out["app"] = web_client.WEB_PREFIX + "/"
    return out


@app.get("/health", tags=["meta"])
def health_check() -> dict:
    return {"status": "ok"}


api_prefix = settings.api_v1_prefix
app.include_router(web_client.router)
app.include_router(auth.router, prefix=api_prefix)
app.include_router(users.router, prefix=api_prefix)
app.include_router(employees.router, prefix=api_prefix)
app.include_router(lab.router, prefix=api_prefix)
app.include_router(intelligence.router, prefix=api_prefix)
app.include_router(documents.router, prefix=api_prefix)
app.include_router(personnel.router, prefix=api_prefix)
app.include_router(notifications.router, prefix=api_prefix)
app.include_router(priorities.router, prefix=api_prefix)
app.include_router(agriculture.router, prefix=api_prefix)
app.include_router(farms.router, prefix=api_prefix)
app.include_router(sync.router, prefix=api_prefix)
app.include_router(sales.router, prefix=api_prefix)
app.include_router(finance.router, prefix=api_prefix)
app.include_router(animals.router, prefix=api_prefix)
app.include_router(livestock.router, prefix=api_prefix)
app.include_router(reproduction.router, prefix=api_prefix)
app.include_router(feeding.router, prefix=api_prefix)
app.include_router(nutrition.router, prefix=api_prefix)
app.include_router(feed_performance.router, prefix=api_prefix)
app.include_router(pharmacy.router, prefix=api_prefix)
app.include_router(emergency.router, prefix=api_prefix)
app.include_router(health_cases.router, prefix=api_prefix)
app.include_router(procurement.router, prefix=api_prefix)
app.include_router(silage.router, prefix=api_prefix)
app.include_router(maintenance.router, prefix=api_prefix)
app.include_router(animal_photos.router, prefix=api_prefix)
app.include_router(approvals.router, prefix=api_prefix)
app.include_router(platform.router, prefix=api_prefix)


@app.exception_handler(FeedError)
async def _feed_error(_request, exc: FeedError):
    """A feed-architecture rule refused the write. The message is written
    for the farmer, so it goes out as `detail` like every other refusal;
    the rule's `code`, when it has one, beside it."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, **({"code": exc.code} if exc.code else {})})


@app.exception_handler(PossibleDuplicate)
async def _possible_duplicate(_request, exc: PossibleDuplicate):
    """409 "Possible duplicate: …" with what confirms it (app/core/duplicates.py)."""
    return JSONResponse(status_code=exc.status_code, content=exc.body())
app.include_router(observations.router, prefix=api_prefix)
app.include_router(tasks.router, prefix=api_prefix)
app.include_router(feed.router, prefix=api_prefix)
app.include_router(production.router, prefix=api_prefix)
app.include_router(health.router, prefix=api_prefix)
app.include_router(recommendations.router, prefix=api_prefix)
app.include_router(reports.router, prefix=api_prefix)
app.include_router(modules.router, prefix=api_prefix)
app.include_router(mouneh.router, prefix=api_prefix)
app.include_router(visits.status_router, prefix=api_prefix)
app.include_router(visits.router, prefix=api_prefix)
