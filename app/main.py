import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.api import api_router
from app.config import settings
from app.core.background import spawn_background
from app.core.http_clients import close_shared_clients
from app.core.middleware import (
    BodySizeLimitMiddleware,
    DownloadAwareGZipMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.database import check_database_connection, engine
from app.repositories.in_memory_store import InMemoryStore

logger = logging.getLogger(__name__)


async def _startup_db_check():
    try:
        await check_database_connection()
        logger.info("Database connection and schema verification succeeded.")
    except (OSError, SQLAlchemyError, RuntimeError) as exc:
        logger.warning(
            "Database startup check failed; API is starting in not-ready state: %s",
            exc,
        )
        InMemoryStore.seed_defaults()


async def _quiz_expiration_loop():
    while True:
        try:
            async with engine.begin() as connection:
                result = await connection.execute(
                    text("SELECT public.finalize_expired_quiz_attempts()")
                )
                finalized_count = int(result.scalar_one())
                if finalized_count:
                    logger.info("Automatically finalized %s expired quiz attempt(s).", finalized_count)
        except (OSError, SQLAlchemyError) as exc:
            logger.warning("Expired quiz attempt processing failed: %s", exc)
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(_: FastAPI):
    expiration_task = None
    if settings.storage_backend == "database":
        spawn_background(_startup_db_check())
        expiration_task = asyncio.create_task(_quiz_expiration_loop())
    else:
        InMemoryStore.seed_defaults()
    try:
        yield
    finally:
        if expiration_task is not None:
            expiration_task.cancel()
            try:
                await expiration_task
            except asyncio.CancelledError:
                pass
        await close_shared_clients()
        if settings.storage_backend == "database":
            await engine.dispose()


app = FastAPI(
    title="ClassOverFlow API",
    description="FastAPI backend for authentication, course management, quizzes, and announcements.",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(DownloadAwareGZipMiddleware, minimum_size=1000)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip().rstrip("/") for origin in settings.cors_allowed_origins.split(",") if origin.strip()
    ],
    # Sign-in uses the Authorization header, never cookies, so other sites get no credentials.
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    expose_headers=["Retry-After", "Content-Disposition"],
)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(api_router)


@app.get("/health/live", tags=["Health"], summary="Check API process")
def health_live():
    return {"status": "alive"}


@app.get("/health/ready", tags=["Health"], summary="Check database readiness")
async def health_ready():
    if settings.storage_backend != "database":
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "storage_backend": settings.storage_backend,
                "database_connected": False,
                "detail": "Set STORAGE_BACKEND=database to enable persistent API storage.",
            },
        )

    try:
        await check_database_connection()
    except (OSError, SQLAlchemyError, RuntimeError) as exc:
        logger.warning("Database readiness check failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "storage_backend": settings.storage_backend,
                "database_connected": False,
                "detail": "Database is unavailable or required schema objects are missing; check server logs.",
            },
        )

    return {
        "status": "ready",
        "storage_backend": settings.storage_backend,
        "database_connected": True,
    }


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = [
        {"type": error["type"], "loc": error["loc"], "msg": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"error": errors})


@app.get("/")
def root():
    return {
        "app": "ClassOverFlow",
        "status": "ready",
        "message": (
            "PostgreSQL storage is active."
            if settings.storage_backend == "database"
            else "Running with temporary in-memory storage."
        ),
    }
