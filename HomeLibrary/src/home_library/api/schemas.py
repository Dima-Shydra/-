from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from home_library.domain.models import BookStatus


class AuthorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    name: str
    open_library_key: str | None = None


class BookResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    isbn: str
    title: str
    publish_year: int | None = None
    publisher: str | None = None
    status: BookStatus
    owner_id: int
    authors: list[AuthorResponse] = Field(default_factory=list)


class BookListResponse(BaseModel):
    items: list[BookResponse]
    total: int
    limit: int
    offset: int


class ImportIsbnRequest(BaseModel):
    isbns: list[str] = Field(min_length=1, max_length=200)
    owner_id: int = Field(gt=0)


class ImportIsbnResponse(BaseModel):
    processed: int
    succeeded: int
    rejected: int
    reasons: dict[str, int]


class LoanCreateRequest(BaseModel):
    book_id: int = Field(gt=0)
    borrower_id: int = Field(gt=0)
    days: int = Field(default=14, ge=1, le=365)


class LoanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    book_id: int
    borrower_id: int
    loaned_at: datetime
    due_at: datetime
    returned_at: datetime | None = None
    idempotency_key: str


class ProblemDetail(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str | None = None
