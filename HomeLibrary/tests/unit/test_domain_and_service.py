from collections.abc import AsyncIterator, Iterable
from datetime import UTC, datetime, timedelta

import pytest

from home_library.domain.exceptions import (
    BookNotAvailableError,
    BookNotLoanedError,
    InvalidEntityError,
)
from home_library.domain.models import Author, Book, BookStatus, Loan, User, UserRole
from home_library.services.library_service import LibraryService
from home_library.sources.open_library import ImportedBookData, ImportStats


class InMemoryUserRepo:
    def __init__(self, users: dict[int, User]) -> None:
        self._users = users

    async def get_by_id(self, user_id: int) -> User | None:
        return self._users.get(user_id)


class InMemoryAuthorRepo:
    def __init__(self) -> None:
        self._by_name: dict[str, Author] = {}
        self._next_id = 1

    async def get_or_create_by_name(
        self,
        name: str,
        open_library_key: str | None = None,
    ) -> Author:
        if name not in self._by_name:
            self._by_name[name] = Author(
                id=self._next_id,
                name=name,
                open_library_key=open_library_key,
            )
            self._next_id += 1
        return self._by_name[name]


class InMemoryBookRepo:
    def __init__(self, books: list[Book] | None = None) -> None:
        self._books: dict[int, Book] = {}
        self._next_id = 1
        for b in books or []:
            if b.id is None:
                b.id = self._next_id
                self._next_id += 1
            self._books[b.id] = b

    async def get_by_id(self, book_id: int) -> Book | None:
        return self._books.get(book_id)

    async def get_by_isbn(self, isbn: str) -> Book | None:
        norm = isbn.replace("-", "").replace(" ", "").strip()
        for b in self._books.values():
            if b.isbn == norm:
                return b
        return None

    async def add(self, book: Book) -> Book:
        if book.id is None:
            book.id = self._next_id
            self._next_id += 1
        self._books[book.id] = book
        return book

    async def save(self, book: Book) -> Book:
        assert book.id is not None
        self._books[book.id] = book
        return book

    async def list_books(
        self,
        *,
        status: BookStatus | None = None,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Book], int]:
        items = list(self._books.values())
        if status is not None:
            items = [b for b in items if b.status == status]
        total = len(items)
        return items[offset : offset + limit], total


class InMemoryLoanRepo:
    def __init__(self) -> None:
        self._loans: list[Loan] = []
        self._next_id = 1

    async def get_by_idempotency_key(self, key: str) -> Loan | None:
        for loan in self._loans:
            if loan.idempotency_key == key:
                return loan
        return None

    async def get_active_by_book_id(self, book_id: int) -> Loan | None:
        for loan in reversed(self._loans):
            if loan.book_id == book_id and loan.is_active:
                return loan
        return None

    async def add(self, loan: Loan) -> Loan:
        if loan.id is None:
            loan.id = self._next_id
            self._next_id += 1
        self._loans.append(loan)
        return loan

    async def save(self, loan: Loan) -> Loan:
        return loan


class StubSource:
    def __init__(self, items: list[ImportedBookData]) -> None:
        self._items = items

    async def iter_books_by_isbn(
        self,
        isbns: Iterable[str],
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


def test_book_isbn_normalization_and_invalid_values() -> None:
    book = Book(isbn="978-0-13-235088-4", title="Clean Code", owner_id=1)
    assert book.isbn == "9780132350884"
    assert book.status == BookStatus.AVAILABLE

    with pytest.raises(InvalidEntityError):
        Book(isbn="123", title="Bad ISBN", owner_id=1)

    with pytest.raises(InvalidEntityError):
        Book(isbn="9780132350884", title="   ", owner_id=1)


def test_loan_state_transitions() -> None:
    now = datetime.now(UTC)
    loan = Loan(
        book_id=1,
        borrower_id=2,
        loaned_at=now,
        due_at=now + timedelta(days=5),
        idempotency_key="k1",
    )
    assert loan.is_active
    loan.return_book(now + timedelta(days=1))
    assert not loan.is_active


@pytest.mark.asyncio
async def test_service_import_deduplicates_and_loans_idempotently() -> None:
    owner = User(id=1, email="o@test.local", full_name="Owner", role=UserRole.OWNER)
    reader = User(id=2, email="r@test.local", full_name="Reader", role=UserRole.READER)
    source = StubSource(
        [
            ImportedBookData(
                isbn="9780132350884",
                title="Clean Code",
                authors=["Robert C. Martin"],
                publish_year=2008,
            ),
        ]
    )
    service = LibraryService(
        book_repo=InMemoryBookRepo(),
        author_repo=InMemoryAuthorRepo(),
        user_repo=InMemoryUserRepo({1: owner, 2: reader}),
        loan_repo=InMemoryLoanRepo(),
        book_source=source,
    )

    stats1 = await service.import_books_by_isbn(["9780132350884"], owner_id=1)
    assert stats1.succeeded == 1

    stats2 = await service.import_books_by_isbn(["9780132350884"], owner_id=1)
    assert stats2.rejected == 1

    loan1 = await service.loan_book(book_id=1, borrower_id=2, days=14, idempotency_key="abc-1")
    loan2 = await service.loan_book(book_id=1, borrower_id=2, days=14, idempotency_key="abc-1")
    assert loan1.id == loan2.id

    with pytest.raises(BookNotAvailableError):
        await service.loan_book(book_id=1, borrower_id=2, days=14, idempotency_key="abc-2")

    returned = await service.return_book(book_id=1)
    assert not returned.is_active

    with pytest.raises(BookNotLoanedError):
        await service.return_book(book_id=1)
