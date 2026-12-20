import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from home_library.domain.models import BookStatus
from home_library.storage.repositories import SqlAlchemyBookRepository


@pytest.mark.asyncio
async def test_seed_pagination_and_search(db_session: AsyncSession) -> None:
    repo = SqlAlchemyBookRepository(db_session)
    page1, total = await repo.list_books(limit=25, offset=0)
    assert total >= 210
    assert len(page1) == 25

    page2, _ = await repo.list_books(limit=25, offset=25)
    assert page1[0].id != page2[0].id

    loaned_items, loaned_total = await repo.list_books(status=BookStatus.LOANED, limit=50)
    assert loaned_total >= 20
    assert all(b.status == BookStatus.LOANED for b in loaned_items)

    found, found_total = await repo.list_books(search="Author 01", limit=50)
    assert found_total >= 1
    assert any("Author 01" in a.name for b in found for a in b.authors)
