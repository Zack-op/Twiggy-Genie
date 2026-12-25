"""Create the FastAPI application and register shared error handling and routes."""

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
import logging
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from mcp.server.transport_security import TransportSecuritySettings

from app.api.routes.health import router as health_router
from app.api.routes.identity import router as identity_router
from app.api.routes.catalog import router as catalog_router
from app.api.routes.cart import router as cart_router
from app.api.routes.orders import router as orders_router
from app.core.errors import AppError
from app.core.settings import get_settings
from app.database import SessionLocal
from app.mcp import BearerAuthMiddleware, MCPPathNormalizer, create_mcp_server
from app.schemas.common import ErrorResponse
from app.services.orders import process_due_orders

logger = logging.getLogger(__name__)


def run_lifecycle_iteration(session_factory: Callable[[], Session], stage_seconds: int) -> int:
    """Process due orders in one database transaction for worker durability."""
    with session_factory() as db:
        with db.begin():
            return process_due_orders(db, stage_seconds=stage_seconds)


def create_app(
    session_factory: Callable[[], Session] | sessionmaker = SessionLocal,
    *,
    start_lifecycle_worker: bool = True,
) -> FastAPI:
    """Build an app with an injectable session factory for isolated integration tests."""
    settings = get_settings()
    mcp_server = create_mcp_server(
        session_factory,
        lifecycle_stage_seconds=settings.lifecycle_stage_seconds,
    )
    mcp_http_app = mcp_server.streamable_http_app(
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.mcp_allowed_hosts,
            allowed_origins=settings.mcp_allowed_origins,
        ),
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """Run MCP sessions and the persisted order poller for this API process."""
        async with mcp_server.session_manager.run():
            task = None
            if start_lifecycle_worker:
                async def poll_orders() -> None:
                    """Poll PostgreSQL for due orders without blocking request handling."""
                    while True:
                        try:
                            await asyncio.to_thread(
                                run_lifecycle_iteration,
                                session_factory,
                                settings.lifecycle_stage_seconds,
                            )
                        except SQLAlchemyError:
                            logger.warning("Order lifecycle poll failed; it will retry.")
                        await asyncio.sleep(settings.lifecycle_poll_seconds)

                task = asyncio.create_task(poll_orders())
            try:
                yield
            finally:
                if task is not None:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    application = FastAPI(
        title="Twiggy-Genie Commerce API",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.session_factory = session_factory
    application.include_router(health_router)
    application.include_router(identity_router)
    application.include_router(catalog_router)
    application.include_router(cart_router)
    application.include_router(orders_router)
    application.add_route(
        "/mcp",
        MCPPathNormalizer(BearerAuthMiddleware(mcp_http_app, session_factory)),
        methods=["GET", "POST", "DELETE"],
        include_in_schema=False,
        name="mcp",
    )

    @application.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        """Serialize stable service errors in the public error contract."""
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(code=exc.code, message=exc.message).model_dump(),
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Return one safe typed validation envelope without echoing private input."""
        return JSONResponse(
            status_code=422,
            content=ErrorResponse(
                code="VALIDATION_ERROR",
                message="One or more request fields are invalid.",
            ).model_dump(),
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """Keep framework route errors within the public error response contract."""
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        message = "The requested resource was not found." if exc.status_code == 404 else "The request could not be completed."
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(code=code, message=message).model_dump(),
        )

    @application.exception_handler(SQLAlchemyError)
    async def database_error_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        """Map persistence failures to a generic safe 503 response."""
        logger.warning("A database request failed; private driver details were suppressed.")
        return JSONResponse(
            status_code=503,
            content=ErrorResponse(
                code="DATABASE_UNAVAILABLE",
                message="The database is temporarily unavailable.",
            ).model_dump(),
        )

    @application.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """Hide unexpected implementation details behind a stable internal error."""
        logger.error("An unexpected API error occurred; private exception details were suppressed.")
        return JSONResponse(
            status_code=500,
            content=ErrorResponse(
                code="INTERNAL_ERROR",
                message="The request could not be completed.",
            ).model_dump(),
        )

    return application


app = create_app()
