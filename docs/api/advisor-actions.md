# Advisor Action Vocabulary

**`advisor_actions_version`: 1.7** — MAJOR.MINOR (MINOR = additive action/field/enum; MAJOR =
rename/removal). The context pack emits this same value as `advisor_actions_version`, so an
advisor can detect when *this* uploaded copy is behind: if the pack's version is higher than the
one stamped here, ask for a re-upload before relying on the vocabulary (tolerate minor gaps).
Changelog at the bottom of this file.

Companion to [`handoff-schema.md`](./handoff-schema.md). That document describes the **context
pack** the advisor *reads*; this one describes the **handoff block** the advisor *writes back*.
Upload both to the advisor (the Claude.ai investing project) as project knowledge.

This file is safe to share with the advisor: it contains the action vocabulary and constraints
only — no hosts, credentials, or internal IDs. The executor (Claude Code, in the IC repo) holds
the API mapping and resolves names to IDs.

## The loop, in one line

```text
context pack ──▶ advisor triages ──▶ ACTIONS ──▶ executed ──▶ receipt ──▶ next pack
```

The action vocabulary below is the **write interface**. There are two ways the same actions get
executed; the vocabulary, the names-not-IDs rule, the approval marks and the `applied` / `skipped`
/ `flagged` outcomes are identical in both:

- **Direct execution (preferred).** An advisor holding an API token with the **`advisor:write`**
  scope (`Authorization: Bearer ict_...`) applies each action itself against the IC API, as the
  token's owner, and posts a receipt (`POST /api/v1/export/handoff-receipts`) as the audit log.
  The token can reach only the endpoints these actions map to, plus the reads needed to resolve a
  name to an ID (alerts, watchlists, accounts, an equity by symbol). Everything else - editing or
  deleting trades, creating accounts, cash movements, settings, auth - answers `403` to a token.
  Actions marked `⚠️ approval required` still need explicit human sign-off *before* they are
  applied; a token does not waive approval. Resolve names yourself: an ambiguous or unknown name is
  `flagged`, never guessed.
- **Handoff block (optional / legacy).** The advisor emits a **handoff block** - a markdown action
  list - and a human or executor applies it. Still supported; the format is described next.

Receipts remain the audit log either way: every action, applied directly or via a block, should be
recorded so it folds into the next pack's `recent_handoffs`.

## Handoff block format (optional / legacy)

Used when actions are handed to a human or executor instead of applied directly. When writing
directly with an `advisor:write` token, the same action list is your plan; the block is not
required.

Emit one fenced block. Start with a one-line `Summary:`, then a numbered list. Each item is an
**ACTION_TYPE — target**, followed by indented `field: value` lines. Mark anything that should not
run without explicit sign-off with `⚠️ approval required`.

```text
## Handoff block

Summary: Carry-trade tier adjustments + new defense watchlist entries

1. ADD_TO_WATCHLIST — KTOS (Crisis Playbook - Hormuz/Carry Trade)
   thesis: Defense primary on Hormuz escalation; tier-1 entry on pullback
   target_price: 18.50
   catalyst_tags: ["hormuz escalation", "defense"]

2. UPDATE_WATCHLIST_ITEM — CCJ (Uranium & Nuclear)
   entry_zones: [{tier: "starter", low: 48, high: 50}, {tier: "core", low: 44, high: 46}]

3. ADD_ALERT — KTOS
   condition_type: below
   threshold_value: 18.50
   notes: Tier-1 entry trigger

4. LOG_TRADE — CCJ
   trade_type: buy
   quantity: 100
   price: 49.20
   account: Roth
   executed_at: 2026-05-12
   ⚠️ approval required

5. LOG_TRADE — CCJ
   trade_type: dividend
   quantity: 300
   price: 0.12
   account: Roth
   ⚠️ approval required
```

Conventions:

- **Refer to targets by name/symbol, never by raw ID.** The executor resolves IDs.
- **One action per list item.** Don't bundle an alert and a watchlist edit into one entry.
- **Mark approvals.** Anything that spends money or changes a position (`LOG_TRADE`,
  `REMOVE_ALERT` on a live trigger) gets `⚠️ approval required`. The executor skips unmarked-but-
  risky actions rather than guess.
- **Check `unsupported_features` in the latest pack first.** Never emit an action that depends on
  anything listed there — it will come back `flagged`.

## Action types

Fields in **bold** are required.

### Alerts

| Action | Fields |
|--------|--------|
| `ADD_ALERT` | **`equity_symbol`** *(or a ratio name)*, **`condition_type`**, **`threshold_value`**, `comparison_period`, `name`, `cooldown_minutes`, `notes`, `is_active` |
| `MODIFY_ALERT` | target = alert **name**; any of the above fields to change |
| `REMOVE_ALERT` | target = alert **name** |

`condition_type` is one of:

| Value | Meaning |
|-------|---------|
| `above` / `below` | price (or a **ratio**, by passing the ratio as the target) vs `threshold_value` |
| `crosses_above` / `crosses_below` | fires on the crossing, not while past it |
| `percent_up` / `percent_down` | percent change over `comparison_period` vs `threshold_value` (a percent, e.g. `5` = ±5%). **`comparison_period` is required** |
| `percent_from_high` | drawdown from the period high (`comparison_period`; defaults to `1y`) |
| `entry_zone` | fires per tier when price enters a watchlist item's entry zone — **no `threshold_value`**; target is the watchlist item. Re-arms only when price exits the entry side |

`comparison_period` (required for `percent_up` / `percent_down`, optional for `percent_from_high`
where it defaults to `1y`) is one of: `1d`, `1w`, `1m`, `3m`, `6m`, `1y`.

### Watchlist

| Action | Fields |
|--------|--------|
| `ADD_TO_WATCHLIST` | **`symbol`**, target = watchlist **name**; `thesis`, `notes`, `target_price`, `track_calendar`, `entry_zones`, `catalyst_tags` |
| `UPDATE_WATCHLIST_ITEM` | target = **symbol (watchlist name)**; any of `thesis`, `notes`, `target_price`, `entry_zones`, `catalyst_tags`. Explicit `null` clears a field |
| `CREATE_WATCHLIST` | **`name`**, `description` |

- `entry_zones`: a list of `{tier, low, high}` — at least one of `low`/`high` per zone. These power
  the per-tier `entry_zone` alert and the pack's zone-status readout.
- `catalyst_tags`: lowercased single-catalyst labels (e.g. `"uranium restart"`). They drive the
  pack's `catalyst_exposures` concentration rollups — keep them consistent across items so a
  cluster aggregates correctly.

### Ratios

| Action | Fields |
|--------|--------|
| `ADD_RATIO` | **`name`**, **`numerator_symbol`**, **`denominator_symbol`**, `description`, `category` (`commodity` / `equity` / `macro` / `crypto`) |

> Forex-leg ratios resolve for currency **pairs** and non-USD legs — `USD/JPY`, `EUR/USD`, or a
> bare `JPY` all map to their Yahoo ticker (`USDJPY=X`, `EURUSD=X`, `JPY=X`). A bare **`USD`** leg
> still won't resolve — `USD` has no price on its own — so use a currency pair (e.g. `USD/JPY`) or
> an ETF proxy (`UUP` for the dollar) instead of a standalone `USD`.

### Calendar

| Action | Fields |
|--------|--------|
| `ADD_CALENDAR_EVENT` | **`event_type`** (`earnings` / `fomc` / `cpi` / `ppi` / `nfp` / `gdp` / `pce` / `custom`, among others), **`title`**, **`event_date`** (`YYYY-MM-DD`), `description`, `importance` (`low` / `medium` / `high`) |
| `UPDATE_CALENDAR_EVENT` | target = event **title**; any of `title`, `event_date`, `event_type`, `description`, `importance` to change |
| `REMOVE_CALENDAR_EVENT` | target = event **title** |

`UPDATE_CALENDAR_EVENT` corrects an event in place — use it when a known event moves (e.g. an
earnings date slips) rather than removing and re-adding. `REMOVE_CALENDAR_EVENT` deletes one that no
longer applies. Neither needs approval (a calendar entry moves no money and holds no position).
Notes:

- **Target by event title; the executor owns title→ID.** Titles aren't guaranteed unique, so add
  `event_date` to disambiguate a collision. On 0 or >1 match, the action comes back `flagged`, not
  guessed.
- **Custom (user-created) events only.** These verbs touch events you added via
  `ADD_CALENDAR_EVENT`. Auto-fetched system events — earnings pulled from Yahoo, seeded macro
  releases (FOMC/CPI/…) — are owned by the data source and can't be edited or deleted this way; an
  attempt comes back `flagged`. To correct an auto-fetched earnings date, leave it for the next
  data-source refresh.

### Trades

| Action | Fields |
|--------|--------|
| `LOG_TRADE` | **`equity_symbol`**, **`trade_type`** (`buy` / `sell` / `short` / `cover` / `dividend` / `split`), **`quantity`**, **`price`**, `fees`, `account` (account **name**), `executed_at` (ISO date or datetime), `notes` — **always `⚠️ approval required`** |

Two of those six are not fills, and their fields mean different things:

- **`dividend`** — cash paid on shares held. `quantity` is the number of shares it paid on,
  `price` is the per-share amount, `fees` is any withholding. It changes no share count.
  **`account` is REQUIRED** here (and only here): a dividend's cash is folded per account, so an
  unassigned one would show in the whole-ledger view and then vanish from that account's balance
  and total return. Omit it and the action comes back `flagged`. Dividends are **manual entry
  only**: propose one when the user tells you a dividend landed, never from a calendar ex-date,
  and never guess the per-share amount.
- **`split`** — a stock split. `quantity` is the **ratio** (`4` for a 4:1, `0.25` for a 1:4
  reverse), `price` **must be `0`**, `fees` **must be `0`** (nothing spends them — a split moves
  no cash), and it carries **no `account`** — a split belongs to the security and adjusts every
  account holding it, so one row is the whole entry. Splits are manual entry too; nothing in the
  app ingests them.

For the four fills, `account` is **optional but recommended**: the trade is filed under that
account, and a sell is only matched against buys **in the same account** (an unassigned trade is
its own bucket). So a sell must carry the same `account` as the buys it closes, or it opens a
negative position in the unassigned bucket instead of closing the real one. Omitting it keeps the
unassigned-by-default behaviour. The account must already exist (accounts are created in the app,
not by a handoff action); an unknown name comes back `flagged`.

`executed_at` is the trade date, optional on every `LOG_TRADE`. Omit it for a trade made today.
Set it to backfill a past trade or to seed an opening position (one `buy` per account and symbol,
quantity and average cost from the broker's positions, dated the day the positions were read).
Lot matching and realized P&L follow `executed_at`, so a backdated row lands in its right place.
A date in the future comes back `flagged`.

`deposit` and `withdrawal` are **not** `LOG_TRADE` values. They have no equity leg and live in the
cash ledger, which has no handoff verb — if the user wants a deposit recorded, say so in prose and
let them enter it. Proposing `LOG_TRADE` with either value comes back `flagged`.

### Trigger playbook (standing orders)

| Action | Fields |
|--------|--------|
| `ADD_TRIGGER` | **`name`**, **`rule`** ("if X"), **`action`** ("then I do Y"), `tier`, linked alert **names** |
| `UPDATE_TRIGGER` | target = trigger **name**; any of `rule`, `action`, `tier`, a new `name`, linked alert **names**. Editing `rule` or `action` — the decision itself — is **⚠️ approval required**; a cosmetic `name`/`tier` change is not |
| `RETIRE_TRIGGER` | target = trigger **name**. **⚠️ approval required** (a standing order is playbook-linked, same as `REMOVE_ALERT` on a live trigger). Trigger-only — never cascades to alerts |

Triggers are pre-committed decisions, not automation — they record *what you'll do* when a level
hits, and the pack reports each one's live `signal` (armed/approaching/hit) from its linked alerts.

`UPDATE_TRIGGER` edits a standing order in place — use it when a trigger's prose goes stale (e.g. an
add ladder gets re-leveled) rather than retiring and re-adding. Notes:

- Target by trigger **name**; the executor owns name→ID. Trigger names aren't unique, so an
  ambiguous or missing name comes back `flagged`, not guessed.
- **The field list above is exact — a trigger has no `notes` field.** It carries only `name`, `rule`,
  `action`, `tier`, `display_order` and its alert links, so provenance and reasoning belong inline in
  `action` (that is where the existing triggers already keep theirs). This matters more than an
  ordinary "don't invent fields" rule: an unrecognized *action type* comes back `flagged`, but an
  unrecognized *field* is dropped silently by request validation — the write returns success and the
  text is simply lost.
- Editing `rule`/`action` is gated. The executor reads the current trigger and **only treats it as
  approved when the `⚠️` mark is present and the change actually touches `rule`/`action`** — an
  unmarked prose edit is `skipped`, same as any unmarked-but-risky action.
- Renaming or rewriting prose leaves the trigger's linked alerts untouched. Re-point links only by
  passing new linked alert **names** — and do so when a linked alert is being *removed* this session
  (the join cascades on alert delete, silently dropping the link).

`RETIRE_TRIGGER` closes a standing order that no longer applies (a thesis broke, a swing closed). It
is **terminal** — a retired trigger is history, not paused; to bring an order back, `ADD_TRIGGER` a
fresh one. Notes:

- **The trigger↔alert relationship is not symmetric, in either direction.** `REMOVE_ALERT` does *not*
  retire a linked trigger — the join cascades, the alert vanishes, but the trigger survives watching
  nothing (`signal: unwatched`). So when you remove the last alert behind a standing order, **pair it
  with a separate `RETIRE_TRIGGER`** in the same block. Conversely, `RETIRE_TRIGGER` does *not* silence
  the trigger's linked alerts — they keep firing on their own; remove or deactivate them with their own
  `REMOVE_ALERT`/`MODIFY_ALERT` if that's the intent.
- Retire when the order is dead; `UPDATE_TRIGGER` when it's only stale (re-leveled, renamed). Don't
  retire-and-re-add to make an edit.

### Lessons (learning loop)

| Action | Fields |
|--------|--------|
| `ADD_LESSON` | **`symbol`** *(or `trade_id`)*, **`thesis_outcome`** (`played_out` / `partial` / `wrong` / `unclear`), **`lesson`**, `tags` |

Lessons are captured at trade close and resurface on the trade-readiness card and in future packs.
Emit one when a closed position taught something worth weighing on the next similar setup.

## What the advisor should *not* do

- Don't emit actions for anything in the pack's `unsupported_features`.
- Don't invent action types or fields outside this table — unrecognized actions are `flagged`, not
  guessed at.
- Don't reference internal IDs; the executor owns the name→ID resolution.
- Don't bundle multiple resources into one action item.

## After execution

The executor (or the advisor itself, when writing directly) posts a receipt (`applied` / `skipped` / `flagged` per action) that folds into the
next context pack's `recent_handoffs`. The advisor reads that to learn what actually happened —
no need to ask. If actions come back `skipped`/`flagged` repeatedly, the cause is usually a missed
approval mark or an `unsupported_features` collision.

## Write-vocabulary changelog

Write-side action additions are tracked here under `advisor_actions_version` (MAJOR.MINOR),
**separate** from the context pack's `schema_version` in
[`handoff-schema.md`](./handoff-schema.md) — that version covers only the read-side pack. A pure
write-vocabulary change (a new action that adds no pack field) bumps **this** version and does
**not** move the pack `schema_version`. The pack emits the current value as
`advisor_actions_version` so the advisor can spot a stale uploaded copy.

| Version | Date | Change |
|---------|------|--------|
| 1.0 | (baseline) | Initial write vocabulary: alerts (`ADD_ALERT` / `MODIFY_ALERT` / `REMOVE_ALERT`), watchlist (`ADD_TO_WATCHLIST` / `UPDATE_WATCHLIST_ITEM` / `CREATE_WATCHLIST`), `ADD_RATIO`, `ADD_CALENDAR_EVENT`, `LOG_TRADE`, `ADD_TRIGGER`, `ADD_LESSON` |
| 1.1 | 2026-06-15 | Added `UPDATE_TRIGGER` — edit a standing order in place (`rule` / `action` / `tier` / `name` / linked alerts); `rule`/`action` edits are approval-gated. And `RETIRE_TRIGGER` — terminal close of a standing order (approval-gated, trigger-only; `POST /triggers/{id}/retire`). Both are pure write-vocab (no read-side pack field added), so pack `schema_version` stayed 1.5 |
| 1.2 | 2026-06-16 | Added `UPDATE_CALENDAR_EVENT` — correct a calendar event in place (`title` / `event_date` / `event_type` / `description` / `importance`; `PUT /events/{id}`) — and `REMOVE_CALENDAR_EVENT` — delete one (`DELETE /events/{id}`). Both target by event title (+ `event_date` to disambiguate), are benign (no approval), and operate on user-created custom events only — auto-fetched system events come back `flagged`. Pure write-vocab (no read-side pack field added), so pack `schema_version` stayed 1.6 |
| 1.3 | 2026-07-18 | Documented the `percent_up` / `percent_down` alert `condition_type` values (percent change over `comparison_period` vs a percent `threshold_value`) and added the `comparison_period` field to `ADD_ALERT`. The create endpoint, `AlertCreate` schema (enum + `comparison_period` validation), and evaluator have accepted these since #48/#51 was fixed; this catches the written contract up so an advisor can construct a valid percent alert. Additive (enum values + a field), so MINOR; pack `schema_version` unchanged (no read-side pack field added) |
| 1.4 | 2026-08-30 | Widened `LOG_TRADE`'s `trade_type` enum with `dividend` and `split` for total-return tracking. Both are manual-entry only and both repurpose `quantity`/`price` — documented above. Added the `account` field (account **name**; the executor resolves it), **required for `dividend`** because dividend cash is folded per account and an unassigned one disappears from that account's balance and NAV; forbidden for `split`, ignored for fills. `split` also requires `fees: 0`. Deliberately NOT added: a cash-ledger verb. `deposit`/`withdrawal` now exist as API endpoints (`/api/v1/cash`), but adding a write verb for money movement is a separate decision from adding a trade type, so the write vocabulary stays silent on it and such a `LOG_TRADE` comes back `flagged`. Additive (enum values + one field), so MINOR; pack `schema_version` unchanged — NAV is a new endpoint, not a new context-pack field |
| 1.5 | 2026-10-01 | `LOG_TRADE` gains an optional `executed_at` (trade date) and honours `account` on the four fills (`buy` / `sell` / `short` / `cover`), which 1.4 ignored. Sells match buys only within one account, so a fill logged without its account could not close a position opened in that account. Both fields already existed on `POST /trades`; this exposes them to the advisor. An unknown account or a future `executed_at` comes back `flagged`. Additive (fields), so MINOR; pack `schema_version` unchanged |
| 1.6 | 2026-10-06 | Direct execution: an API token with the new `advisor:write` scope may apply the vocabulary itself, instead of emitting a handoff block for a human to run. The token is allow-listed to exactly the endpoints the actions map to (alerts, watchlists and items, ratios, calendar events, `POST /trades`, triggers incl. retire, lessons, `POST /export/handoff-receipts`) plus name-resolution reads (`GET` alerts / watchlists / accounts / equity by symbol). No action was added, renamed or removed; trades can be created but not edited or deleted, and accounts and cash cannot be created. Handoff blocks become optional/legacy; receipts stay the audit log and approval marks still apply. Additive (new execution path, no vocabulary change), so MINOR; pack `schema_version` unchanged |
| 1.7 | 2026-12-23 | New API token scope `app:read`: live data over `GET` only (alerts and their history, watchlists, triggers, accounts, portfolio, calendar events, lessons; the exact routes are in `docs/SECURITY.md`). It applies no action, and what `advisor:write` can reach is unchanged. No action was added, renamed or removed. Additive (a token's reach), so MINOR; pack `schema_version` unchanged |
