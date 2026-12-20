from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from home_library.domain.models import BookStatus, UserRole
from home_library.storage.database import Base

book_authors = Table(
    "book_authors",
    Base.metadata,
    Column("book_id", ForeignKey("books.id", ondelete="CASCADE"), primary_key=True),
    Column("author_id", ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True),
)


class UserORM(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", native_enum=False),
        default=UserRole.READER,
        nullable=False,
    )

    owned_books: Mapped[list["BookORM"]] = relationship(back_populates="owner")
    loans: Mapped[list["LoanORM"]] = relationship(back_populates="borrower")


class AuthorORM(Base):
    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    open_library_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

    books: Mapped[list["BookORM"]] = relationship(
        secondary=book_authors,
        back_populates="authors",
    )


class BookORM(Base):
    __tablename__ = "books"
    __table_args__ = (Index("ix_books_status_title", "status", "title"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    isbn: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    publish_year: Mapped[int | None] = mapped_column(nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[BookStatus] = mapped_column(
        Enum(BookStatus, name="book_status", native_enum=False),
        default=BookStatus.AVAILABLE,
        nullable=False,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    owner: Mapped["UserORM"] = relationship(back_populates="owned_books")
    authors: Mapped[list["AuthorORM"]] = relationship(
        secondary=book_authors,
        back_populates="books",
    )
    loans: Mapped[list["LoanORM"]] = relationship(back_populates="book")


class LoanORM(Base):
    __tablename__ = "loans"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_loans_idempotency_key"),
        Index("ix_loans_book_returned", "book_id", "returned_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("books.id", ondelete="RESTRICT"),
        nullable=False,
    )
    borrower_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    loaned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)

    book: Mapped["BookORM"] = relationship(back_populates="loans")
    borrower: Mapped["UserORM"] = relationship(back_populates="loans")
