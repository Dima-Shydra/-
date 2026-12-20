from collections.abc import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from home_library.domain.models import Author, Book, BookStatus, Loan, User
from home_library.storage.models import AuthorORM, BookORM, LoanORM, UserORM


def _to_domain_user(row: UserORM) -> User:
    return User(
        id=row.id,
        email=row.email,
        full_name=row.full_name,
        role=row.role,
    )


def _to_domain_author(row: AuthorORM) -> Author:
    return Author(
        id=row.id,
        name=row.name,
        open_library_key=row.open_library_key,
    )


def _to_domain_book(row: BookORM) -> Book:
    return Book(
        id=row.id,
        isbn=row.isbn,
        title=row.title,
        owner_id=row.owner_id,
        publish_year=row.publish_year,
        publisher=row.publisher,
        status=row.status,
        authors=[_to_domain_author(a) for a in row.authors],
    )


def _to_domain_loan(row: LoanORM) -> Loan:
    return Loan(
        id=row.id,
        book_id=row.book_id,
        borrower_id=row.borrower_id,
        loaned_at=row.loaned_at,
        due_at=row.due_at,
        returned_at=row.returned_at,
        idempotency_key=row.idempotency_key,
    )


class SqlAlchemyUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: int) -> User | None:
        row = await self._session.get(UserORM, user_id)
        return _to_domain_user(row) if row is not None else None


class SqlAlchemyAuthorRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create_by_name(
        self,
        name: str,
        open_library_key: str | None = None,
    ) -> Author:
        clean_name = name.strip()
        stmt = select(AuthorORM).where(AuthorORM.name == clean_name)
        result = await self._session.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing is not None:
            return _to_domain_author(existing)

        row = AuthorORM(name=clean_name, open_library_key=open_library_key)
        self._session.add(row)
        await self._session.flush()
        return _to_domain_author(row)


class SqlAlchemyBookRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, book_id: int) -> Book | None:
        stmt = select(BookORM).options(selectinload(BookORM.authors)).where(BookORM.id == book_id)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_domain_book(row) if row is not None else None

    async def get_by_isbn(self, isbn: str) -> Book | None:
        normalized = isbn.replace("-", "").replace(" ", "").strip()
        stmt = (
            select(BookORM).options(selectinload(BookORM.authors)).where(BookORM.isbn == normalized)
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_domain_book(row) if row is not None else None

    async def add(self, book: Book) -> Book:
        author_rows: list[AuthorORM] = []
        for author in book.authors:
            if author.id is not None:
                author_row = await self._session.get(AuthorORM, author.id)
                if author_row is not None:
                    author_rows.append(author_row)
                    continue
            stmt = select(AuthorORM).where(AuthorORM.name == author.name)
            res = await self._session.execute(stmt)
            found = res.scalar_one_or_none()
            if found is None:
                found = AuthorORM(name=author.name, open_library_key=author.open_library_key)
                self._session.add(found)
                await self._session.flush()
            author_rows.append(found)

        row = BookORM(
            isbn=book.isbn,
            title=book.title,
            publish_year=book.publish_year,
            publisher=book.publisher,
            status=book.status,
            owner_id=book.owner_id,
            authors=author_rows,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row, attribute_names=["authors"])
        return _to_domain_book(row)

    async def save(self, book: Book) -> Book:
        if book.id is None:
            raise ValueError("Cannot save a book without id")
        row = await self._session.get(BookORM, book.id)
        if row is None:
            raise ValueError(f"Book {book.id} not found")
        row.title = book.title
        row.publish_year = book.publish_year
        row.publisher = book.publisher
        row.status = book.status
        await self._session.flush()
        await self._session.refresh(row, attribute_names=["authors"])
        return _to_domain_book(row)

    async def list_books(
        self,
        *,
        status: BookStatus | None = None,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[Sequence[Book], int]:
        filters = []
        if status is not None:
            filters.append(BookORM.status == status)
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            filters.append(
                or_(
                    BookORM.title.ilike(pattern),
                    BookORM.isbn.ilike(pattern),
                    BookORM.authors.any(AuthorORM.name.ilike(pattern)),
                )
            )

        count_stmt = select(func.count()).select_from(BookORM)
        if filters:
            count_stmt = count_stmt.where(*filters)
        total = int((await self._session.execute(count_stmt)).scalar_one())

        items_stmt = (
            select(BookORM)
            .options(selectinload(BookORM.authors))
            .order_by(BookORM.id)
            .limit(limit)
            .offset(offset)
        )
        if filters:
            items_stmt = items_stmt.where(*filters)

        rows = (await self._session.execute(items_stmt)).scalars().all()
        return [_to_domain_book(r) for r in rows], total


class SqlAlchemyLoanRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_idempotency_key(self, key: str) -> Loan | None:
        stmt = select(LoanORM).where(LoanORM.idempotency_key == key)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_domain_loan(row) if row is not None else None

    async def get_active_by_book_id(self, book_id: int) -> Loan | None:
        stmt = (
            select(LoanORM)
            .where(LoanORM.book_id == book_id, LoanORM.returned_at.is_(None))
            .order_by(LoanORM.loaned_at.desc())
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_domain_loan(row) if row is not None else None

    async def add(self, loan: Loan) -> Loan:
        row = LoanORM(
            book_id=loan.book_id,
            borrower_id=loan.borrower_id,
            loaned_at=loan.loaned_at,
            due_at=loan.due_at,
            returned_at=loan.returned_at,
            idempotency_key=loan.idempotency_key,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_domain_loan(row)

    async def save(self, loan: Loan) -> Loan:
        if loan.id is None:
            raise ValueError("Cannot save a loan without id")
        row = await self._session.get(LoanORM, loan.id)
        if row is None:
            raise ValueError(f"Loan {loan.id} not found")
        row.returned_at = loan.returned_at
        row.due_at = loan.due_at
        await self._session.flush()
        return _to_domain_loan(row)
