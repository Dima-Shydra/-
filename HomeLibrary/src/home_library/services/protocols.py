from collections.abc import AsyncIterator, Iterable, Sequence
from typing import Protocol

from home_library.domain.models import Author, Book, BookStatus, Loan, User
from home_library.sources.open_library import ImportedBookData, ImportStats


class BookSource(Protocol):
    """Протокол внешнего источника книг по ISBN."""

    def iter_books_by_isbn(
        self,
        isbns: Iterable[str],
        stats: ImportStats | None = None,
    ) -> AsyncIterator[ImportedBookData]: ...


class UserRepository(Protocol):
    async def get_by_id(self, user_id: int) -> User | None: ...


class AuthorRepository(Protocol):
    async def get_or_create_by_name(
        self,
        name: str,
        open_library_key: str | None = None,
    ) -> Author: ...


class BookRepository(Protocol):
    async def get_by_id(self, book_id: int) -> Book | None: ...

    async def get_by_isbn(self, isbn: str) -> Book | None: ...

    async def add(self, book: Book) -> Book: ...

    async def save(self, book: Book) -> Book: ...

    async def list_books(
        self,
        *,
        status: BookStatus | None = None,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[Sequence[Book], int]: ...


class LoanRepository(Protocol):
    async def get_by_idempotency_key(self, key: str) -> Loan | None: ...

    async def get_active_by_book_id(self, book_id: int) -> Loan | None: ...

    async def add(self, loan: Loan) -> Loan: ...

    async def save(self, loan: Loan) -> Loan: ...
