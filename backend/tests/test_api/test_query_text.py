"""A NUL character in a query is answered with 422 on every route."""

from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.services.equity import EquityService
from tests.factories import create_test_equity, create_test_lesson
from tests.test_api.test_route_guards import (
    MIN_SWEEP_ROUTES,
    _concrete,
    _iter_api_routes,
)

REFUSED = {
    "detail": [
        {
            "type": "nul_in_query",
            "loc": ["query"],
            "msg": "The query must not contain a NUL character",
        }
    ]
}

NUL_QUERIES = [
    "/api/v1/changes?symbol=%00",
    "/api/v1/changes?symbol=AB%00",
    "/api/v1/lessons?symbol=%00",
    "/api/v1/lessons?tag=%00",
    "/api/v1/ratios?category=%00",
    "/api/v1/equity/search?q=%00",
    "/api/v1/alerts?symbol=%00",
    "/api/v1/trades?equity_id=%00",
    "/api/v1/news/watchlist?limit=%00",
]
# Answers without a login.
PUBLIC_NUL_QUERY = "/api/v1/events?equity_symbol=%00"


@pytest.fixture
def search(monkeypatch) -> AsyncMock:
    """The equity search, without the database and the outside provider."""
    mock = AsyncMock(return_value=[])
    monkeypatch.setattr(EquityService, "search", mock)
    return mock


@pytest.mark.parametrize("url", [*NUL_QUERIES, PUBLIC_NUL_QUERY])
async def test_a_nul_is_refused(authed_client: AsyncClient, search, url: str):
    response = await authed_client.get(url)
    assert response.status_code == 422, response.text
    assert response.json() == REFUSED
    search.assert_not_awaited()


@pytest.mark.parametrize(
    "query",
    [
        "%00=x",
        "ta%00g=x",
        "tag=x&unknown=%00",
        "tag=a%00&tag=x",
        "tag=x&tag=%00",
        "tag=x&t%00=1&t%00=2",
    ],
)
async def test_every_name_and_every_value_is_checked(
    authed_client: AsyncClient, query: str
):
    response = await authed_client.get(f"/api/v1/lessons?{query}")
    assert response.status_code == 422, response.text
    assert response.json() == REFUSED


async def test_the_answer_does_not_repeat_the_query(authed_client: AsyncClient):
    """Also not through the error of another parameter of the same request."""
    response = await authed_client.get("/api/v1/lessons?limit=secret&tag=marker%00")
    assert response.status_code == 422
    assert response.json() == REFUSED


async def test_every_api_route_refuses_a_nul(authed_client: AsyncClient):
    """Reads the live route table, so a route added later is covered as well."""
    wrong = []
    seen = 0
    for path, methods, _ in _iter_api_routes(app):
        for method in sorted(methods):
            seen += 1
            response = await authed_client.request(
                method, f"{_concrete(path)}?unknown=%00"
            )
            if response.status_code != 422 or response.json() != REFUSED:
                wrong.append(f"{method} {path}: {response.status_code}")
    assert seen >= MIN_SWEEP_ROUTES, f"only {seen} routes found"
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("url", NUL_QUERIES)
async def test_without_a_login_the_answer_stays_401(client: AsyncClient, url: str):
    refused = await client.get(url)
    plain = await client.get(url.replace("%00", "x"))
    assert (refused.status_code, plain.status_code) == (401, 401)
    assert refused.json() == plain.json()


async def test_a_public_route_refuses_a_nul_without_a_login(client: AsyncClient):
    response = await client.get(PUBLIC_NUL_QUERY)
    assert response.status_code == 422
    assert response.json() == REFUSED


async def test_ordinary_text_still_filters(
    authed_client: AsyncClient, db: AsyncSession, test_user
):
    equity = await create_test_equity(db, symbol="QTXT")
    lesson = await create_test_lesson(db, equity, test_user, tags=["natgas"])
    for query, expected in (
        ("symbol=qtxt", [lesson.id]),
        ("tag=NATGAS", [lesson.id]),
        ("tag=other", []),
        ("tag=other&tag=natgas", [lesson.id]),
    ):
        response = await authed_client.get(f"/api/v1/lessons?{query}")
        assert response.status_code == 200, response.text
        assert [row["id"] for row in response.json()["data"]] == expected, query


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/changes?symbol=AB",
        "/api/v1/changes?symbol=%2500",
        "/api/v1/lessons?symbol=%2500",
        "/api/v1/lessons?tag=%2500",
        "/api/v1/lessons?%2500=x",
        "/api/v1/ratios?category=%2500",
        "/api/v1/alerts?symbol=%2500",
        "/api/v1/trades?symbol=%2500",
        "/api/v1/news/watchlist?symbol=%2500",
        "/api/v1/events?equity_symbol=%2500",
        "/api/v1/alerts",
        "/health",
    ],
)
async def test_ordinary_text_and_no_query_are_answered(
    authed_client: AsyncClient, url: str
):
    response = await authed_client.get(url)
    assert response.status_code == 200, response.text


async def test_the_search_receives_the_text_decoded_once(
    authed_client: AsyncClient, search
):
    response = await authed_client.get("/api/v1/equity/search?q=%2500")
    assert response.status_code == 200, response.text
    search.assert_awaited_once_with("%00", 20)


async def test_another_validation_error_keeps_its_answer(authed_client: AsyncClient):
    response = await authed_client.get("/api/v1/lessons?limit=0")
    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "greater_than_equal",
                "loc": ["query", "limit"],
                "msg": "Input should be greater than or equal to 1",
                "input": "0",
                "ctx": {"ge": 1},
            }
        ]
    }


def test_the_check_adds_nothing_to_the_api_schema():
    names = {
        parameter["name"]
        for path in app.openapi()["paths"].values()
        for operation in path.values()
        for parameter in operation.get("parameters", [])
    }
    assert "symbol" in names
    assert not any("query" in name for name in names)
