from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from home_library.api.app import Settings, create_app
from home_library.domain.models import Author, Book, BookStatus, Loan, User, UserRole
from home_library.sources.open_library import ImportedBookData, ImportStats
from home_library.storage.database import Base, DatabaseManager
from home_library.storage.seed import seed_database


class FakeBookSource:
    def __init__(self, items: list[ImportedBookData]) -> None:
        self._items = items

    async def iter_books_by_isbn(
        self,
        isbns: list[str],
        stats: ImportStats | None = None,
    ) -> AsyncIterator[ImportedBookData]:
        for isbn in isbns:
            if stats is not None:
                stats.processed += 1
            for item in self._items:
                if item.isbn == isbn:
                    if stats is not None:
                        stats.succeeded += 1
                    yield item
                    break


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    db = DatabaseManager.from_url("sqlite+aiosqlite:///:memory:")
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with db.session_factory() as session:
        await seed_database(session)
        yield session
    await db.dispose()


@pytest.fixture
def sample_loan() -> Loan:
    now = datetime.now(UTC)
    return Loan(
        book_id=1,
        borrower_id=2,
        loaned_at=now,
        due_at=now + timedelta(days=7),
        idempotency_key="idem-test-1",
    )


@pytest.fixture
def sample_book() -> Book:
    return Book(
        isbn="9780132350884",
        title="Clean Code",
        owner_id=1,
        publish_year=2008,
        publisher="Prentice Hall",
        status=BookStatus.AVAILABLE,
        authors=[Author(name="Robert C. Martin")],
    )


@pytest.fixture
def sample_users() -> tuple[User, User]:
    owner = User(id=1, email="owner@example.com", full_name="Owner", role=UserRole.OWNER)
    reader = User(id=2, email="reader@example.com", full_name="Reader", role=UserRole.READER)
    return owner, reader


@pytest_asyncio.fixture
async def api_client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    db_file = tmp_path / "test.db"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{db_file}")
    db = DatabaseManager.from_url(settings.database_url)
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with db.session_factory() as session:
        await seed_database(session)
    await db.dispose()

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client
