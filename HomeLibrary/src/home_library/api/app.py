import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from home_library.api.schemas import (
    BookListResponse,
    BookResponse,
    ImportIsbnRequest,
    ImportIsbnResponse,
    LoanCreateRequest,
    LoanResponse,
    ProblemDetail,
)
from home_library.domain.exceptions import (
    BookNotAvailableError,
    BookNotLoanedError,
    DomainError,
    InvalidEntityError,
    LoanAlreadyReturnedError,
)
from home_library.domain.models import BookStatus
from home_library.services.library_service import LibraryService
from home_library.sources.open_library import OpenLibraryClient
from home_library.storage.database import DatabaseManager
from home_library.storage.repositories import (
    SqlAlchemyAuthorRepository,
    SqlAlchemyBookRepository,
    SqlAlchemyLoanRepository,
    SqlAlchemyUserRepository,
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HOME_LIBRARY_", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./home_library.db"
    open_library_base_url: str = "https://openlibrary.org"
    log_level: str = "INFO"


def configure_json_logging(level_name: str) -> logging.Logger:
    logger = logging.getLogger("home_library.api")
    logger.setLevel(getattr(logging, level_name.upper(), logging.INFO))
    logger.handlers.clear()
    handler = logging.StreamHandler()

    class JsonFormatter(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            payload: dict[str, Any] = {
                "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            }
            for field_name in ("request_id", "correlation_id", "method", "path", "status_code"):
                if hasattr(record, field_name):
                    payload[field_name] = getattr(record, field_name)
            return json.dumps(payload, ensure_ascii=False)

    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def _problem_response(
    *,
    status: int,
    title: str,
    detail: str,
    instance: str,
    problem_type: str = "about:blank",
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ProblemDetail(
        type=problem_type,
        title=title,
        status=status,
        detail=detail,
        instance=instance,
    )
    merged_headers = {"Content-Type": "application/problem+json"}
    if headers:
        merged_headers.update(headers)
    return JSONResponse(status_code=status, content=body.model_dump(), headers=merged_headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    logger = configure_json_logging(cfg.log_level)
    db = DatabaseManager.from_url(cfg.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.db = db
        try:
            yield
        finally:
            await db.dispose()

    app = FastAPI(title="Home Library Inventory Service", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def observability_middleware(request: Request, call_next: Any) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        correlation_id = request.headers.get("X-Correlation-ID") or request_id
        request.state.request_id = request_id
        request.state.correlation_id = correlation_id
        start = time.perf_counter()

        response: Response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Correlation-ID"] = correlation_id
        logger.info(
            f"{request.method} {request.url.path} completed in {elapsed_ms}ms",
            extra={
                "request_id": request_id,
                "correlation_id": correlation_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
            },
        )
        return response

    @app.exception_handler(BookNotAvailableError)
    async def handle_not_available(request: Request, exc: BookNotAvailableError) -> JSONResponse:
        return _problem_response(
            status=409,
            title="Book Not Available",
            detail=str(exc),
            instance=str(request.url.path),
            problem_type="https://homelibrary.local/problems/book-not-available",
        )

    @app.exception_handler(BookNotLoanedError)
    async def handle_not_loaned(request: Request, exc: BookNotLoanedError) -> JSONResponse:
        return _problem_response(
            status=409,
            title="Book Not Loaned",
            detail=str(exc),
            instance=str(request.url.path),
            problem_type="https://homelibrary.local/problems/book-not-loaned",
        )

    @app.exception_handler(LoanAlreadyReturnedError)
    async def handle_already_returned(
        request: Request,
        exc: LoanAlreadyReturnedError,
    ) -> JSONResponse:
        return _problem_response(
            status=409,
            title="Loan Already Returned",
            detail=str(exc),
            instance=str(request.url.path),
            problem_type="https://homelibrary.local/problems/loan-already-returned",
        )

    @app.exception_handler(InvalidEntityError)
    async def handle_invalid_entity(request: Request, exc: InvalidEntityError) -> JSONResponse:
        return _problem_response(
            status=422,
            title="Invalid Domain Entity",
            detail=str(exc),
            instance=str(request.url.path),
            problem_type="https://homelibrary.local/problems/invalid-entity",
        )

    @app.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return _problem_response(
            status=400,
            title="Domain Error",
            detail=str(exc),
            instance=str(request.url.path),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        detail_str = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return _problem_response(
            status=exc.status_code,
            title="HTTP Error",
            detail=detail_str,
            instance=str(request.url.path),
            headers=dict(exc.headers) if exc.headers else None,
        )

    async def get_session() -> AsyncIterator[AsyncSession]:
        async for sess in db.session():
            yield sess

    SessionDep = Annotated[AsyncSession, Depends(get_session)]

    async def get_service(
        session: SessionDep,
    ) -> AsyncIterator[LibraryService]:
        async with OpenLibraryClient(base_url=cfg.open_library_base_url) as client:
            service = LibraryService(
                book_repo=SqlAlchemyBookRepository(session),
                author_repo=SqlAlchemyAuthorRepository(session),
                user_repo=SqlAlchemyUserRepository(session),
                loan_repo=SqlAlchemyLoanRepository(session),
                book_source=client,
            )
            yield service

    ServiceDep = Annotated[LibraryService, Depends(get_service)]

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/books", response_model=BookListResponse)
    async def list_books(
        session: SessionDep,
        status: Annotated[BookStatus | None, Query()] = None,
        search: Annotated[str | None, Query(max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> BookListResponse:
        repo = SqlAlchemyBookRepository(session)
        items, total = await repo.list_books(
            status=status,
            search=search,
            limit=limit,
            offset=offset,
        )
        return BookListResponse(
            items=[BookResponse.model_validate(b) for b in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    @app.post("/books/import-isbn", response_model=ImportIsbnResponse, status_code=201)
    async def import_books(
        payload: ImportIsbnRequest,
        session: SessionDep,
        service: ServiceDep,
    ) -> ImportIsbnResponse:
        stats = await service.import_books_by_isbn(payload.isbns, owner_id=payload.owner_id)
        await session.commit()
        return ImportIsbnResponse(
            processed=stats.processed,
            succeeded=stats.succeeded,
            rejected=stats.rejected,
            reasons=stats.reasons or {},
        )

    @app.post("/loans", response_model=LoanResponse, status_code=201)
    async def create_loan(
        payload: LoanCreateRequest,
        idempotency_key: Annotated[
            str,
            Header(min_length=1, max_length=128, alias="Idempotency-Key"),
        ],
        session: SessionDep,
        service: ServiceDep,
    ) -> LoanResponse:
        loan = await service.loan_book(
            book_id=payload.book_id,
            borrower_id=payload.borrower_id,
            days=payload.days,
            idempotency_key=idempotency_key,
        )
        await session.commit()
        return LoanResponse.model_validate(loan)

    @app.post("/loans/{book_id}/return", response_model=LoanResponse)
    async def return_loan(
        book_id: int,
        session: SessionDep,
        service: ServiceDep,
    ) -> LoanResponse:
        loan = await service.return_book(book_id=book_id)
        await session.commit()
        return LoanResponse.model_validate(loan)

    return app
