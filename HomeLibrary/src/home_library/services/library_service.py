from datetime import UTC, datetime, timedelta

from home_library.domain.exceptions import (
    BookNotAvailableError,
    BookNotLoanedError,
    InvalidEntityError,
)
from home_library.domain.models import Author, Book, Loan, UserRole
from home_library.services.protocols import (
    AuthorRepository,
    BookRepository,
    BookSource,
    LoanRepository,
    UserRepository,
)
from home_library.sources.open_library import ImportStats


class LibraryService:
    """Сценарии работы библиотеки: импорт по ISBN, выдача и возврат книг."""

    def __init__(
        self,
        *,
        book_repo: BookRepository,
        author_repo: AuthorRepository,
        user_repo: UserRepository,
        loan_repo: LoanRepository,
        book_source: BookSource,
    ) -> None:
        self._books = book_repo
        self._authors = author_repo
        self._users = user_repo
        self._loans = loan_repo
        self._source = book_source

    async def import_books_by_isbn(
        self,
        isbns: list[str],
        *,
        owner_id: int,
    ) -> ImportStats:
        owner = await self._users.get_by_id(owner_id)
        if owner is None:
            raise InvalidEntityError(f"Owner user {owner_id} does not exist")
        if owner.role != UserRole.OWNER:
            raise InvalidEntityError(f"User {owner_id} does not have owner role")

        stats = ImportStats()
        async for item in self._source.iter_books_by_isbn(isbns, stats=stats):
            existing = await self._books.get_by_isbn(item.isbn)
            if existing is not None:
                stats.record_rejection("duplicate_isbn")
                if stats.succeeded > 0:
                    stats.succeeded -= 1
                continue

            resolved_authors: list[Author] = []
            for author_name in item.authors:
                author = await self._authors.get_or_create_by_name(author_name)
                resolved_authors.append(author)

            book = Book(
                isbn=item.isbn,
                title=item.title,
                owner_id=owner_id,
                publish_year=item.publish_year,
                publisher=item.publisher,
                authors=resolved_authors,
            )
            await self._books.add(book)

        return stats

    async def loan_book(
        self,
        *,
        book_id: int,
        borrower_id: int,
        days: int,
        idempotency_key: str,
    ) -> Loan:
        if days <= 0 or days > 365:
            raise InvalidEntityError("Loan duration must be between 1 and 365 days")

        existing_loan = await self._loans.get_by_idempotency_key(idempotency_key)
        if existing_loan is not None:
            return existing_loan

        borrower = await self._users.get_by_id(borrower_id)
        if borrower is None:
            raise InvalidEntityError(f"Borrower user {borrower_id} does not exist")

        book = await self._books.get_by_id(book_id)
        if book is None:
            raise InvalidEntityError(f"Book {book_id} does not exist")

        book.mark_loaned()
        now = datetime.now(UTC)
        loan = Loan(
            book_id=book.id if book.id is not None else book_id,
            borrower_id=borrower.id if borrower.id is not None else borrower_id,
            loaned_at=now,
            due_at=now + timedelta(days=days),
            idempotency_key=idempotency_key,
        )

        await self._books.save(book)
        return await self._loans.add(loan)

    async def return_book(self, *, book_id: int) -> Loan:
        book = await self._books.get_by_id(book_id)
        if book is None:
            raise InvalidEntityError(f"Book {book_id} does not exist")

        active_loan = await self._loans.get_active_by_book_id(book_id)
        if active_loan is None:
            raise BookNotLoanedError(f"No active loan found for book {book_id}")

        try:
            book.mark_returned()
        except BookNotAvailableError as exc:
            raise BookNotLoanedError(str(exc)) from exc

        active_loan.return_book()
        await self._books.save(book)
        return await self._loans.save(active_loan)
