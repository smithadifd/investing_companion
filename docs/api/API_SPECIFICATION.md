# API Specification

Base URL: `/api/v1`

## Overview

RESTful API with JSON request/response bodies. Authentication via JWT Bearer tokens (Phase 5+).

---

## Common Response Formats

### Success Response
```json
{
  "data": { ... },
  "meta": {
    "timestamp": "2025-01-31T12:00:00Z",
    "request_id": "uuid"
  }
}
```

### List Response
```json
{
  "data": [ ... ],
  "meta": {
    "total": 100,
    "page": 1,
    "per_page": 20,
    "pages": 5
  }
}
```

### Error Response
```json
{
  "error": {
    "code": "EQUITY_NOT_FOUND",
    "message": "Equity with symbol 'XYZ' not found",
    "details": { ... }
  }
}
```

### NUL character in a query

A query whose parameter name or value holds a NUL character (`%00`) is refused
with 422 on every route, before the route runs. The answer does not repeat the
text that was sent. A route that needs a login answers 401 first.

```json
{
  "detail": [
    {
      "type": "nul_in_query",
      "loc": ["query"],
      "msg": "The query must not contain a NUL character"
    }
  ]
}
```

---

## Endpoints by Phase

### Phase 1: Prototype

#### Equities

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/equity/search` | Search equities by name/symbol |
| GET | `/equity/{symbol}` | Get equity details |
| GET | `/equity/{symbol}/quote` | Get current quote |
| GET | `/equity/{symbol}/history` | Get price history |

**GET /equity/search**
```
Query Params:
  q: string (required) - Search query
  limit: int (default: 20) - Max results
  asset_type: string - Filter by type (stock, etf, etc.)

Response:
{
  "data": [
    {
      "symbol": "AAPL",
      "name": "Apple Inc.",
      "exchange": "NASDAQ",
      "asset_type": "stock"
    }
  ]
}
```

**GET /equity/{symbol}**
```
Response:
{
  "data": {
    "symbol": "AAPL",
    "name": "Apple Inc.",
    "exchange": "NASDAQ",
    "asset_type": "stock",
    "sector": "Technology",
    "industry": "Consumer Electronics",
    "quote": { ... },           // Embedded current quote
    "fundamentals": { ... }     // Embedded fundamentals
  }
}
```

**GET /equity/{symbol}/quote**
```
Response:
{
  "data": {
    "symbol": "AAPL",
    "price": 185.50,
    "change": 2.30,
    "change_percent": 1.26,
    "open": 183.00,
    "high": 186.20,
    "low": 182.80,
    "volume": 52000000,
    "market_cap": 2850000000000,
    "timestamp": "2025-01-31T16:00:00Z"
  }
}
```

**GET /equity/{symbol}/history**
```
Query Params:
  period: string - 1d, 5d, 1mo, 3mo, 6mo, 1y, 2y, 5y, 10y, max
  interval: string - 1m, 5m, 15m, 30m, 1h, 1d, 1wk, 1mo

Response:
{
  "data": {
    "symbol": "AAPL",
    "interval": "1d",
    "history": [
      {
        "timestamp": "2025-01-30T00:00:00Z",
        "open": 182.00,
        "high": 184.50,
        "low": 181.20,
        "close": 183.20,
        "volume": 48000000
      }
    ]
  }
}
```

---

### Phase 2: MVP

#### Watchlists

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/watchlists` | List all watchlists |
| POST | `/watchlists` | Create watchlist |
| GET | `/watchlists/{id}` | Get watchlist with items |
| GET | `/watchlists/by-symbol/{symbol}` | Items for one symbol across the caller's watchlists, each with its list name (session auth only; not open to API tokens) |
| PUT | `/watchlists/{id}` | Update watchlist |
| DELETE | `/watchlists/{id}` | Delete watchlist |
| POST | `/watchlists/{id}/items` | Add item to watchlist |
| PUT | `/watchlists/{id}/items/{item_id}` | Update watchlist item |
| DELETE | `/watchlists/{id}/items/{item_id}` | Remove item |

Every answer of a `/watchlists` route that shows a watchlist item carries
`latest_close` and `latest_close_at`: the newest stored daily close and its
time, both null when no price is stored. `GET /watchlists/{id}/export` is the
exception among them: its items are `WatchlistExportItem` and carry neither field.

**POST /watchlists**
```
Request:
{
  "name": "Uranium Plays",
  "description": "Nuclear renaissance thesis",
  "is_default": false
}

Response:
{
  "data": {
    "id": 1,
    "name": "Uranium Plays",
    "description": "Nuclear renaissance thesis",
    "is_default": false,
    "item_count": 0,
    "created_at": "2025-01-31T12:00:00Z"
  }
}
```

**POST /watchlists/{id}/items**
```
Request:
{
  "symbol": "CCJ",
  "notes": "Largest pure-play uranium producer",
  "target_price": 75.00,
  "thesis": "Supply deficit + demand growth from AI data centers"
}

Response (201, DataResponse of WatchlistItemResponse):
{
  "data": {
    "id": 1,
    "watchlist_id": 1,
    "equity_id": 1,
    "notes": "Largest pure-play uranium producer",
    "target_price": "75.00",
    "thesis": "Supply deficit + demand growth from AI data centers",
    "track_calendar": true,
    "entry_zones": [],
    "zone_statuses": [],
    "catalyst_tags": [],
    "added_at": "2025-01-31T12:00:00Z",
    "equity": {
      "id": 1,
      "symbol": "CCJ",
      "name": "Cameco Corporation",
      "exchange": null,
      "sector": null
    },
    "quote": null,
    "latest_close": null,
    "latest_close_at": null
  },
  "meta": {
    "timestamp": "2025-01-31T12:00:00",
    "request_id": null
  }
}
```

#### Import/Export

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/watchlists/import` | Import a watchlist from JSON |
| GET | `/watchlists/{id}/export` | Export watchlist |
| GET | `/export/contract-docs` | The advisor contract docs (`handoff-schema.md`, `advisor-actions.md`) as deployed |

**GET /export/contract-docs**

Returns both advisor contract docs from the running app, so a client always
gets the docs that match the deployed context pack (`GET /export/context-pack`).
Same auth as the pack: a login session, or an API token with `pack:read`.
```json
{
  "schema_version": "1.7",
  "advisor_actions_version": "1.4",
  "handoff_schema": {
    "filename": "handoff-schema.md",
    "stamp": "1.7",
    "expected_stamp": "1.7",
    "stamp_matches": true,
    "content": "# Handoff Loop Schema (v1.7) ..."
  },
  "advisor_actions": { "filename": "advisor-actions.md", "...": "..." }
}
```
`stamp` is parsed from the doc itself; `stamp_matches` is false (and the doc is
still served) if it differs from the pack's version constant. Answers 503 if a
doc is not available on the deployment.

**GET /watchlists/{id}/export**

Returns `WatchlistExport` itself, not wrapped in `data`. Answers 404 when the watchlist is missing.
```
Response (WatchlistExport):
{
  "name": "Uranium Plays",
  "description": "Nuclear renaissance thesis",
  "exported_at": "2025-01-31T12:00:00Z",
  "items": [
    {
      "symbol": "CCJ",
      "name": "Cameco Corporation",
      "notes": "Largest pure-play uranium producer",
      "target_price": "75.00",
      "thesis": "Supply deficit",
      "entry_zones": null,
      "catalyst_tags": null,
      "track_calendar": true,
      "added_at": "2025-01-31T12:00:00Z"
    }
  ]
}
```

**POST /watchlists/import**
```
Request (WatchlistImport):
{
  "name": "Uranium Plays",
  "description": "Nuclear renaissance thesis",
  "items": [
    {
      "symbol": "CCJ",
      "notes": "Largest pure-play uranium producer",
      "target_price": 75.00,
      "thesis": "Supply deficit"
    }
  ]
}

Response (201, DataResponse of WatchlistResponse):
{
  "data": {
    "id": 1,
    "name": "Uranium Plays",
    "description": "Nuclear renaissance thesis",
    "is_default": false,
    "items": [
      {
        "id": 1,
        "watchlist_id": 1,
        "equity_id": 1,
        "notes": "Largest pure-play uranium producer",
        "target_price": "75.00",
        "thesis": "Supply deficit",
        "track_calendar": true,
        "entry_zones": [],
        "zone_statuses": [],
        "catalyst_tags": [],
        "added_at": "2025-01-31T12:00:00Z",
        "equity": {
          "id": 1,
          "symbol": "CCJ",
          "name": "Cameco Corporation",
          "exchange": null,
          "sector": null
        },
        "quote": null,
        "latest_close": null,
        "latest_close_at": null
      }
    ],
    "created_at": "2025-01-31T12:00:00Z",
    "updated_at": "2025-01-31T12:00:00Z"
  },
  "meta": {
    "timestamp": "2025-01-31T12:00:00",
    "request_id": null
  }
}
```

A symbol the route cannot resolve is left out of the new list. The answer does not name that symbol or say that it was left out. The list is still created.

In demo mode the route is closed. It answers 403 with the detail "This action is disabled in demo mode." and does not import.

#### Analysis

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/equity/{symbol}/technicals` | Get technical indicators |
| GET | `/equity/{symbol}/fundamentals` | Get fundamental analysis |
| GET | `/equity/{symbol}/peers` | Get peer comparison |

**GET /equity/{symbol}/technicals**
```
Query Params:
  indicators: string[] - sma_20, sma_50, sma_200, rsi, macd, bollinger

Response:
{
  "data": {
    "symbol": "AAPL",
    "indicators": {
      "sma_20": 182.50,
      "sma_50": 178.30,
      "sma_200": 172.00,
      "rsi_14": 58.5,
      "macd": {
        "macd": 2.1,
        "signal": 1.8,
        "histogram": 0.3
      }
    },
    "signals": {
      "trend": "bullish",
      "above_sma_200": true,
      "rsi_condition": "neutral"
    }
  }
}
```

---

### Phase 3: Intelligence

#### AI Analysis

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/ai/analyze` | AI analysis of equity/watchlist |
| GET | `/ai/analyze/stream` | SSE streaming analysis |

**POST /ai/analyze**
```
Request:
{
  "type": "equity",  // or "watchlist", "ratio", "custom"
  "target": "CCJ",   // symbol or watchlist_id
  "prompt": "What's the bull and bear case?",
  "include_context": true  // Include fundamentals, technicals
}

Response (non-streaming):
{
  "data": {
    "analysis": "## Bull Case\n\n...",
    "context_used": ["fundamentals", "technicals", "price_history"],
    "model": "claude-sonnet-5",
    "tokens_used": 1500
  }
}
```

**GET /ai/analyze/stream**
```
Query Params: Same as POST body

Response: Server-Sent Events
event: message
data: {"content": "## Bull Case\n\n"}

event: message
data: {"content": "Cameco is positioned..."}

event: done
data: {"tokens_used": 1500}
```

#### Ratios

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/ratios` | List all ratios |
| POST | `/ratios` | Create custom ratio |
| GET | `/ratios/{id}` | Get ratio details |
| GET | `/ratios/{id}/history` | Get ratio price history |
| PUT | `/ratios/{id}` | Update ratio |
| DELETE | `/ratios/{id}` | Delete ratio |
| POST | `/ratios/{id}/favorite` | Toggle favorite |

**GET /ratios/{id}/history**
```
Query Params:
  period: string - 1mo, 3mo, 6mo, 1y, 5y

Response:
{
  "data": {
    "ratio": {
      "id": 1,
      "name": "Gold/Silver",
      "numerator": "GLD",
      "denominator": "SLV"
    },
    "current_value": 84.5,
    "history": [
      {"timestamp": "2025-01-30", "value": 83.2},
      {"timestamp": "2025-01-29", "value": 84.0}
    ],
    "stats": {
      "high_52w": 92.0,
      "low_52w": 78.5,
      "avg_5y": 82.0
    }
  }
}
```

#### Market Overview

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/market/indices` | Get major indices |
| GET | `/market/sectors` | Get sector performance |
| GET | `/market/movers` | Get top gainers/losers |

**GET /market/sectors**
```
Query Params:
  period: string - 1d, 1w, 1mo, ytd, 1y

Response:
{
  "data": {
    "period": "1d",
    "sectors": [
      {"name": "Energy", "symbol": "XLE", "change_percent": 2.5, "rank": 1},
      {"name": "Financials", "symbol": "XLF", "change_percent": 1.2, "rank": 2},
      {"name": "Technology", "symbol": "XLK", "change_percent": -0.5, "rank": 11}
    ]
  }
}
```

---

### Phase 4: Alerts

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/alerts` | List all alerts |
| POST | `/alerts` | Create alert |
| GET | `/alerts/{id}` | Get alert details |
| PUT | `/alerts/{id}` | Update alert |
| DELETE | `/alerts/{id}` | Delete alert |
| POST | `/alerts/{id}/toggle` | Toggle active status |
| GET | `/alerts/{id}/history` | Get trigger history |
| GET | `/alerts/history` | Trigger history of all alerts (`limit` 1-500, default 100; `offset` from 0) |

**POST /alerts**
```
Request:
{
  "name": "CCJ above $60",
  "equity_symbol": "CCJ",  // or "ratio_id": 1
  "condition_type": "ABOVE",
  "threshold_value": 60.00,
  "cooldown_minutes": 60,
  "notes": "Consider trimming position"
}

Response:
{
  "data": {
    "id": 1,
    "name": "CCJ above $60",
    "equity": {"symbol": "CCJ", "name": "Cameco"},
    "condition_type": "ABOVE",
    "threshold_value": 60.00,
    "is_active": true,
    "current_price": 52.30,
    "created_at": "2025-01-31T12:00:00Z"
  }
}
```

---

### Phase 5: Authentication

#### Auth Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/auth/register` | Create account |
| POST | `/auth/login` | Get JWT tokens |
| POST | `/auth/refresh` | Refresh access token |
| POST | `/auth/logout` | Revoke refresh token |
| GET | `/auth/me` | Get current user |
| PUT | `/auth/password` | Change password |
| GET | `/auth/sessions` | List active sessions |
| DELETE | `/auth/sessions/{id}` | Revoke session |

**POST /auth/login**
```
Request:
{
  "email": "user@example.com",
  "password": "securepassword"
}

Response:
{
  "data": {
    "access_token": "eyJ...",
    "refresh_token": "eyJ...",
    "token_type": "bearer",
    "expires_in": 1800
  }
}
```

**POST /auth/refresh**
```
Request:
{
  "refresh_token": "eyJ..."
}

Response:
{
  "data": {
    "access_token": "eyJ...",
    "token_type": "bearer",
    "expires_in": 1800
  }
}
```

#### Settings Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/settings` | Get user settings |
| PUT | `/settings` | Update settings |
| GET | `/settings/ai` | Get AI-specific settings |
| PUT | `/settings/ai` | Update AI settings |

**PUT /settings/ai**
```
Request:
{
  "claude_api_key": "sk-...",
  "discord_webhook_url": "https://discord.com/api/webhooks/..."
}
```

---

### Phase 6: Trades

#### Trade Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/trades` | List trades with filters |
| POST | `/trades` | Record trade |
| GET | `/trades/{id}` | Get trade details |
| PUT | `/trades/{id}` | Update trade |
| DELETE | `/trades/{id}` | Delete trade |

**POST /trades**
```
Request:
{
  "symbol": "CCJ",
  "trade_type": "BUY",  // BUY, SELL, SHORT, COVER
  "quantity": 100,
  "price": 52.30,
  "fees": 0.00,
  "executed_at": "2025-01-31T10:30:00Z",
  "notes": "Adding to uranium position"
}

Response:
{
  "data": {
    "id": "uuid",
    "equity": {"symbol": "CCJ", "name": "Cameco Corporation"},
    "trade_type": "BUY",
    "quantity": 100,
    "price": 52.30,
    "total_value": 5230.00,
    "fees": 0.00,
    "executed_at": "2025-01-31T10:30:00Z",
    "notes": "Adding to uranium position",
    "created_at": "2025-01-31T10:35:00Z"
  }
}
```

**GET /trades**
```
Query Params:
  symbol: string - Filter by equity symbol
  trade_type: string - Filter by type (BUY, SELL, etc.)
  start_date: date - Filter from date
  end_date: date - Filter to date
  limit: int - Max results (default 50, max 500)
  offset: int - Pagination offset
```

#### Portfolio Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/portfolio/positions` | Get current positions |
| GET | `/portfolio/summary` | Get P&L summary |
| GET | `/portfolio/performance` | Get performance metrics |
| GET | `/trades/portfolio` | Positions and totals; `include_quotes=false` asks for no price and leaves every field that needs one null |

**GET /portfolio/positions**
```
Response:
{
  "data": [
    {
      "equity": {"symbol": "CCJ", "name": "Cameco", "current_price": 55.20},
      "quantity": 100,
      "avg_cost_basis": 52.30,
      "current_value": 5520.00,
      "unrealized_pnl": 290.00,
      "unrealized_pnl_percent": 5.54,
      "first_purchase": "2025-01-15T10:30:00Z"
    }
  ],
  "meta": {
    "total_value": 15230.00,
    "total_unrealized_pnl": 850.00
  }
}
```

**GET /portfolio/performance**
```
Response:
{
  "data": {
    "total_trades": 45,
    "winning_trades": 28,
    "losing_trades": 17,
    "win_rate": 0.622,
    "avg_win": 450.00,
    "avg_loss": -180.00,
    "profit_factor": 2.50,
    "total_realized_pnl": 4250.00,
    "best_trade": {"symbol": "NVDA", "pnl": 1200.00},
    "worst_trade": {"symbol": "COIN", "pnl": -350.00},
    "current_streak": {"type": "win", "count": 3}
  }
}
```

#### Position Sizing

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/tools/position-size` | Calculate position size |

**POST /tools/position-size**
```
Request:
{
  "account_size": 50000.00,
  "risk_percent": 2.0,
  "entry_price": 52.30,
  "stop_loss_price": 48.00
}

Response:
{
  "data": {
    "risk_amount": 1000.00,
    "position_size": 232,
    "position_value": 12133.60,
    "potential_loss": 998.16,
    "risk_reward_1_to_2": 60.60,
    "risk_reward_1_to_3": 65.20
  }
}
```

---

### Phase 6.5: Calendar & Events (Planned)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/events` | List events with filters |
| POST | `/events` | Create custom event |
| GET | `/events/{id}` | Get event details |
| PUT | `/events/{id}` | Update event |
| DELETE | `/events/{id}` | Delete custom event |
| GET | `/events/calendar` | Calendar view by month/week |
| GET | `/events/upcoming` | Next N days of events |
| GET | `/events/watchlist` | Events for watchlist equities |
| GET | `/equity/{symbol}/events` | Events for specific equity |

**GET /events/upcoming**
```
Query Params:
  days: int - Number of days ahead (default 7)
  event_types: string[] - Filter by types
  watchlist_only: bool - Only watchlist equities
  importance: string - Filter by importance

Response:
{
  "data": [
    {
      "id": "uuid",
      "event_type": "earnings",
      "equity": {"symbol": "CCJ", "name": "Cameco"},
      "event_date": "2025-02-05",
      "title": "Q4 2024 Earnings",
      "importance": "high",
      "is_confirmed": true
    },
    {
      "id": "uuid",
      "event_type": "fomc",
      "event_date": "2025-01-29",
      "title": "FOMC Meeting Day 2",
      "importance": "high"
    }
  ]
}
```

---

## Authentication (Phase 5+)

All endpoints except `/auth/*` require authentication.

```
Authorization: Bearer <access_token>
```

Access tokens expire in 15 minutes. Use refresh token to get new access token.

Single-user mode: Authentication can be disabled via environment variable for simpler setups.

---

## Rate Limiting

| Tier | Limit |
|------|-------|
| Unauthenticated | 30 req/min |
| Authenticated | 100 req/min |
| AI endpoints | 10 req/min |

Response headers:
```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1706706000
```

---

## WebSocket (Future)

For real-time updates:

```
ws://localhost:8000/ws/quotes

// Subscribe to quotes
{"action": "subscribe", "symbols": ["AAPL", "CCJ"]}

// Receive updates
{"symbol": "AAPL", "price": 185.60, "timestamp": "..."}
```
