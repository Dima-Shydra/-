from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from home_library.domain.models import BookStatus, UserRole
from home_library.storage.models import AuthorORM, BookORM, UserORM


async def seed_database(session: AsyncSession, *, target_books: int = 210) -> int:
    """Идемпотентно наполняет базу тестовыми пользователями, авторами и книгами."""
    existing_owner = (
        await session.execute(select(UserORM).where(UserORM.email == "owner@homelibrary.local"))
    ).scalar_one_or_none()
    if existing_owner is None:
        owner = UserORM(
            email="owner@homelibrary.local",
            full_name="Library Owner",
            role=UserRole.OWNER,
        )
        session.add(owner)
        await session.flush()
    else:
        owner = existing_owner

    reader = (
        await session.execute(select(UserORM).where(UserORM.email == "reader@homelibrary.local"))
    ).scalar_one_or_none()
    if reader is None:
        reader = UserORM(
            email="reader@homelibrary.local",
            full_name="Alex Reader",
            role=UserRole.READER,
        )
        session.add(reader)
        await session.flush()

    authors: list[AuthorORM] = []
    for idx in range(1, 26):
        name = f"Author {idx:02d}"
        existing_author = (
            await session.execute(select(AuthorORM).where(AuthorORM.name == name))
        ).scalar_one_or_none()
        if existing_author is None:
            a = AuthorORM(name=name, open_library_key=f"/authors/OL{idx:04d}A")
            session.add(a)
            authors.append(a)
        else:
            authors.append(existing_author)
    await session.flush()

    count_stmt = select(func.count()).select_from(BookORM)
    current_count = int((await session.execute(count_stmt)).scalar_one())
    created = 0
    for idx in range(1, target_books + 1):
        isbn = f"978000000{idx:04d}"
        existing_book = (
            await session.execute(select(BookORM).where(BookORM.isbn == isbn))
        ).scalar_one_or_none()
        if existing_book is not None:
            continue

        primary_author = authors[idx % len(authors)]
        secondary_author = authors[(idx + 1) % len(authors)]
        book_authors_list = [primary_author, secondary_author] if idx % 3 == 0 else [primary_author]
        status = BookStatus.LOANED if idx % 10 == 0 else BookStatus.AVAILABLE

        book = BookORM(
            isbn=isbn,
            title=f"Home Library Edition #{idx:03d}",
            publish_year=1990 + (idx % 35),
            publisher=f"Press House {(idx % 7) + 1}",
            status=status,
            owner_id=owner.id,
            authors=book_authors_list,
        )
        session.add(book)
        created += 1

    await session.commit()
    return current_count + created
