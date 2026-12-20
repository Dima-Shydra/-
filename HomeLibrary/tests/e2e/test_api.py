import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_and_books_pagination(api_client: AsyncClient) -> None:
    health = await api_client.get("/health")
    assert health.status_code == 200
    assert "X-Request-ID" in health.headers

    resp = await api_client.get("/books", params={"limit": 10, "offset": 0})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 210
    assert len(data["items"]) == 10


@pytest.mark.asyncio
async def test_loan_idempotency_conflict_and_return(api_client: AsyncClient) -> None:
    headers = {"Idempotency-Key": "e2e-loan-key-001"}
    payload = {"book_id": 1, "borrower_id": 2, "days": 7}

    first = await api_client.post("/loans", json=payload, headers=headers)
    assert first.status_code == 201
    loan_id = first.json()["id"]

    replay = await api_client.post("/loans", json=payload, headers=headers)
    assert replay.status_code == 201
    assert replay.json()["id"] == loan_id

    conflict = await api_client.post(
        "/loans",
        json={"book_id": 1, "borrower_id": 2, "days": 7},
        headers={"Idempotency-Key": "e2e-loan-key-002"},
    )
    assert conflict.status_code == 409
    assert conflict.headers["content-type"].startswith("application/problem+json")
    assert conflict.json()["status"] == 409

    returned = await api_client.post("/loans/1/return")
    assert returned.status_code == 200
    assert returned.json()["returned_at"] is not None
