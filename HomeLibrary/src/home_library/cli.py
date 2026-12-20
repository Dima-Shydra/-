import asyncio
import json
from typing import Annotated

import typer

from home_library.api.app import Settings
from home_library.services.library_service import LibraryService
from home_library.sources.open_library import OpenLibraryClient
from home_library.storage.database import Base, DatabaseManager
from home_library.storage.repositories import (
    SqlAlchemyAuthorRepository,
    SqlAlchemyBookRepository,
    SqlAlchemyLoanRepository,
    SqlAlchemyUserRepository,
)
from home_library.storage.seed import seed_database

cli = typer.Typer(help="CLI для керування сервісом обліку домашньої бібліотеки")


@cli.command("init-db")
def init_db() -> None:
    """Створює таблиці БД та заповнює початкові дані."""
    cfg = Settings()

    async def _run() -> int:
        db = DatabaseManager.from_url(cfg.database_url)
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with db.session_factory() as session:
            total = await seed_database(session)
        await db.dispose()
        return total

    total_books = asyncio.run(_run())
    typer.echo(f"Database initialized. Total books in catalog: {total_books}")


@cli.command("import-isbn")
def import_isbn(
    isbn: Annotated[list[str], typer.Option("--isbn", help="ISBN для імпорту з Open Library")],
    owner_id: Annotated[int, typer.Option("--owner-id", help="ID власника бібліотеки")] = 1,
) -> None:
    """Імпортує книги за ISBN із Open Library API."""
    cfg = Settings()

    async def _run() -> dict[str, object]:
        db = DatabaseManager.from_url(cfg.database_url)
        async with (
            db.session_factory() as session,
            OpenLibraryClient(
                base_url=cfg.open_library_base_url,
            ) as client,
        ):
            service = LibraryService(
                book_repo=SqlAlchemyBookRepository(session),
                author_repo=SqlAlchemyAuthorRepository(session),
                user_repo=SqlAlchemyUserRepository(session),
                loan_repo=SqlAlchemyLoanRepository(session),
                book_source=client,
            )
            stats = await service.import_books_by_isbn(list(isbn), owner_id=owner_id)
            await session.commit()
        await db.dispose()
        return {
            "processed": stats.processed,
            "succeeded": stats.succeeded,
            "rejected": stats.rejected,
            "reasons": stats.reasons or {},
        }

    result = asyncio.run(_run())
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli()
