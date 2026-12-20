import asyncio
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(slots=True)
class ImportedBookData:
    isbn: str
    title: str
    authors: list[str]
    publish_year: int | None = None
    publisher: str | None = None


@dataclass(slots=True)
class ImportStats:
    processed: int = 0
    succeeded: int = 0
    rejected: int = 0
    reasons: dict[str, int] | None = None

    def record_rejection(self, reason: str) -> None:
        self.rejected += 1
        if self.reasons is None:
            self.reasons = {}
        self.reasons[reason] = self.reasons.get(reason, 0) + 1


class OpenLibraryClient:
    """Асинхронный клиент к Open Library Book API по ISBN."""

    def __init__(
        self,
        base_url: str = "https://openlibrary.org",
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        base_backoff: float = 0.5,
        min_interval_seconds: float = 0.2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._base_backoff = base_backoff
        self._min_interval = min_interval_seconds
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "OpenLibraryClient":
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout),
                headers={"User-Agent": "HomeLibraryCoursework/0.1 (educational project)"},
            )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _fetch_json(self, isbn: str) -> dict[str, Any] | None:
        if self._client is None:
            raise RuntimeError("OpenLibraryClient must be used inside 'async with'")

        url = f"{self._base_url}/api/books"
        params = {"bibkeys": f"ISBN:{isbn}", "format": "json", "jscmd": "data"}

        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.get(url, params=params)
                if response.status_code == 429 or response.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"Retryable status {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    return None
                raw_book = payload.get(f"ISBN:{isbn}")
                return raw_book if isinstance(raw_book, dict) else None
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError):
                if attempt >= self._max_retries:
                    raise
                await asyncio.sleep(self._base_backoff * (2**attempt))

        return None

    @staticmethod
    def _parse_book(isbn: str, raw: dict[str, Any]) -> ImportedBookData | None:
        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            return None

        raw_authors = raw.get("authors")
        authors: list[str] = []
        if isinstance(raw_authors, list):
            for item in raw_authors:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    name = item["name"].strip()
                    if name:
                        authors.append(name)

        publish_year: int | None = None
        publish_date = raw.get("publish_date")
        if isinstance(publish_date, str):
            for token in publish_date.replace(",", " ").split():
                if token.isdigit() and len(token) == 4:
                    year = int(token)
                    if 1000 <= year <= 2100:
                        publish_year = year
                        break

        publisher: str | None = None
        raw_publishers = raw.get("publishers")
        if isinstance(raw_publishers, list) and raw_publishers:
            first_pub = raw_publishers[0]
            if isinstance(first_pub, dict) and isinstance(first_pub.get("name"), str):
                publisher = first_pub["name"].strip() or None

        return ImportedBookData(
            isbn=isbn,
            title=title.strip(),
            authors=authors,
            publish_year=publish_year,
            publisher=publisher,
        )

    async def iter_books_by_isbn(
        self,
        isbns: Iterable[str],
        stats: ImportStats | None = None,
    ) -> AsyncIterator[ImportedBookData]:
        """Лениво забирает и нормализует книги по списку ISBN без загрузки всех в память."""
        for raw_isbn in isbns:
            if stats is not None:
                stats.processed += 1

            clean_isbn = raw_isbn.replace("-", "").replace(" ", "").strip()
            if len(clean_isbn) not in (10, 13):
                if stats is not None:
                    stats.record_rejection("invalid_isbn")
                continue

            try:
                raw_data = await self._fetch_json(clean_isbn)
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError):
                if stats is not None:
                    stats.record_rejection("source_unavailable")
                if self._min_interval > 0:
                    await asyncio.sleep(self._min_interval)
                continue

            if raw_data is None:
                if stats is not None:
                    stats.record_rejection("not_found_or_malformed")
                if self._min_interval > 0:
                    await asyncio.sleep(self._min_interval)
                continue

            parsed = self._parse_book(clean_isbn, raw_data)
            if parsed is None:
                if stats is not None:
                    stats.record_rejection("missing_title")
                if self._min_interval > 0:
                    await asyncio.sleep(self._min_interval)
                continue

            if stats is not None:
                stats.succeeded += 1
            yield parsed

            if self._min_interval > 0:
                await asyncio.sleep(self._min_interval)
