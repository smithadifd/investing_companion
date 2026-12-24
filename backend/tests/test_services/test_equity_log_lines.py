"""The log lines of get_or_create_equity: no API token, no exception text.

All tokens here are made up.
"""

import logging
from unittest.mock import AsyncMock

import pytest

from app.services.equity import EquityService

EQUITY_LOG = "app.services.equity"
TOKEN = "ict_madeup00_not-a-real-token_123"


@pytest.fixture
def service(db):
    service = EquityService(db)
    service.yahoo.get_info = AsyncMock(return_value=None)
    return service


async def _printed(caplog, service: EquityService, symbol: str) -> list[str]:
    """Look ``symbol`` up; return the lines as a handler prints them."""
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=EQUITY_LOG):
        await service.get_or_create_equity(symbol)
    formatter = logging.Formatter("%(levelname)s %(message)s")
    return [formatter.format(r) for r in caplog.records if r.name == EQUITY_LOG]


@pytest.mark.parametrize(
    ("symbol", "shown"),
    [
        pytest.param(TOKEN, "ict_[redacted]", id="token"),
        pytest.param(f"X/{TOKEN}/Y", "X/ict_[redacted]", id="token-inside"),
        pytest.param("%6%39" + TOKEN[1:], "ict_[redacted]", id="nested-escape"),
        pytest.param("BRK.B", "BRK.B", id="ordinary-symbol"),
    ],
)
async def test_lines_for_an_unknown_symbol(caplog, service, symbol, shown):
    assert await _printed(caplog, service, symbol) == [
        f"INFO Fetching equity info from Yahoo for: {shown}",
        f"WARNING No info found for symbol: {shown}",
    ]


async def test_line_for_an_error_names_only_the_class(caplog, service):
    service.yahoo.get_info.side_effect = RuntimeError(f"404 for {TOKEN}")
    assert await _printed(caplog, service, TOKEN) == [
        "INFO Fetching equity info from Yahoo for: ict_[redacted]",
        "ERROR Error in get_or_create_equity for ict_[redacted]: RuntimeError",
    ]
    assert all(record.exc_info is None for record in caplog.records)


async def test_lines_for_a_stored_symbol(caplog, service):
    """The provider's client gives back the symbol it was asked for, so the stored
    one is the caller's text too. Capitals do not change an encoded prefix."""
    symbol = "%69%63%74%5Fabc"
    service.yahoo.get_info.return_value = {"symbol": symbol, "longName": "Made Up"}
    assert await _printed(caplog, service, symbol) == [
        "INFO Fetching equity info from Yahoo for: ict_[redacted]",
        "INFO Created new equity: ict_[redacted]",
    ]
    assert await _printed(caplog, service, symbol) == [
        "INFO Found existing equity: ict_[redacted]"
    ]


async def test_lines_for_an_ordinary_stored_symbol(caplog, service):
    service.yahoo.get_info.return_value = {"symbol": "zzmu.a", "longName": "Made Up"}
    assert await _printed(caplog, service, "zzmu.a") == [
        "INFO Fetching equity info from Yahoo for: zzmu.a",
        "INFO Created new equity: ZZMU.A",
    ]
    assert await _printed(caplog, service, "zzmu.a") == [
        "INFO Found existing equity: ZZMU.A"
    ]
