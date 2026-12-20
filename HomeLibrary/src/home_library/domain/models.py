from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from home_library.domain.exceptions import (
    BookNotAvailableError,
    BookNotLoanedError,
    InvalidEntityError,
    LoanAlreadyReturnedError,
)


class UserRole(StrEnum):
    OWNER = "owner"
    READER = "reader"


class BookStatus(StrEnum):
    AVAILABLE = "available"
    LOANED = "loaned"


@dataclass(frozen=True, slots=True)
class Author:
    name: str
    id: int | None = None
    open_library_key: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise InvalidEntityError("Author name must not be empty")


@dataclass(frozen=True, slots=True)
class User:
    email: str
    full_name: str
    role: UserRole = UserRole.READER
    id: int | None = None

    def __post_init__(self) -> None:
        if "@" not in self.email or not self.email.strip():
            raise InvalidEntityError("Invalid user email")
        if not self.full_name.strip():
            raise InvalidEntityError("User full_name must not be empty")


@dataclass(slots=True)
class Book:
    isbn: str
    title: str
    owner_id: int
    id: int | None = None
    publish_year: int | None = None
    publisher: str | None = None
    status: BookStatus = BookStatus.AVAILABLE
    authors: list[Author] = field(default_factory=list)

    def __post_init__(self) -> None:
        normalized_isbn = self.isbn.replace("-", "").replace(" ", "").strip()
        if len(normalized_isbn) not in (10, 13):
            raise InvalidEntityError("ISBN must be 10 or 13 characters long")
        object.__setattr__(self, "isbn", normalized_isbn)
        if not self.title.strip():
            raise InvalidEntityError("Book title must not be empty")
        if self.publish_year is not None and not (1000 <= self.publish_year <= 2100):
            raise InvalidEntityError("publish_year is out of reasonable range")

    def mark_loaned(self) -> None:
        if self.status != BookStatus.AVAILABLE:
            raise BookNotAvailableError(f"Book {self.isbn} is already loaned")
        self.status = BookStatus.LOANED

    def mark_returned(self) -> None:
        if self.status != BookStatus.LOANED:
            raise BookNotLoanedError(f"Book {self.isbn} is not currently loaned")
        self.status = BookStatus.AVAILABLE


@dataclass(slots=True)
class Loan:
    book_id: int
    borrower_id: int
    due_at: datetime
    idempotency_key: str
    id: int | None = None
    loaned_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    returned_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.idempotency_key.strip():
            raise InvalidEntityError("idempotency_key must not be empty")
        if self.due_at <= self.loaned_at:
            raise InvalidEntityError("due_at must be later than loaned_at")

    @property
    def is_active(self) -> bool:
        return self.returned_at is None

    def return_book(self, returned_at: datetime | None = None) -> None:
        if self.returned_at is not None:
            raise LoanAlreadyReturnedError("Loan has already been returned")
        self.returned_at = returned_at or datetime.now(UTC)
