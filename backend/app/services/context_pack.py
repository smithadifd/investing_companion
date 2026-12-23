"""Context pack assembly - the app->conversation half of the handoff loop.

Composes existing services into one versioned snapshot. Deliberately makes
zero external API calls: positions come from the trade log (TradeService
fetches quotes through the normal 5-minute cache), alert distances use
``last_checked_value`` from the check loop, and watchlist target status uses
the latest persisted daily close. The pack is therefore cheap to generate
and at most a few minutes stale.
"""

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.alert import Alert, AlertHistory
from app.db.models.equity import Equity
from app.db.models.price_history import PriceHistory
from app.db.models.watchlist import Watchlist, WatchlistItem
from app.schemas.context_pack import (
    ContextPack,
    PackAlert,
    PackEvent,
    PackExposure,
    PackHandoff,
    PackLesson,
    PackPosition,
    PackPlaybookTrigger,
    PackTradeSummary,
    PackTrigger,
    PackWatchlistItem,
    PackWatchlistThesis,
)
from app.services.economic_event import EconomicEventService
from app.services.entry_zones import build_zone_statuses, parse_zones
from app.services.exposure import build_catalyst_clusters, catalyst_symbol_map
from app.services.handoff import HandoffService
from app.services.lesson import LessonService
from app.services.trade import TradeService
from app.services.trigger import TriggerService, _is_stale

logger = logging.getLogger(__name__)

# Distance (percent) at which an armed alert is reported as "approaching"
APPROACHING_THRESHOLD_PCT = Decimal("3")

# Capabilities an external advisor must not emit handoff actions for.
# Shrinks as features ship; the advisor adapts from the pack alone.
UNSUPPORTED_FEATURES = [
    "percent_from_high_on_ratios",
    "options_data",
]


class ContextPackService:
    """Builds the versioned state export."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.trade_service = TradeService(db)
        self.event_service = EconomicEventService(db)
        self.handoff_service = HandoffService(db)
        self.lesson_service = LessonService(db)

    async def build(self, user_id: UUID) -> ContextPack:
        # Per-account so positions carry account context; the same ticker in
        # two accounts is two rows. Rollup totals sum the disjoint partitions.
        portfolio = await self.trade_service.get_portfolio(user_id, by_account=True)
        performance = await self.trade_service.get_performance(user_id)

        positions = [
            PackPosition(
                symbol=p.equity.symbol,
                name=p.equity.name,
                account=p.account.name if p.account else None,
                quantity=p.quantity,
                avg_cost_basis=p.avg_cost_basis,
                current_price=p.current_price,
                current_value=p.current_value,
                unrealized_pnl=p.unrealized_pnl,
                unrealized_pnl_percent=p.unrealized_pnl_percent,
                realized_pnl=p.realized_pnl,
            )
            for p in portfolio.positions
        ]

        # Exposures aggregate by symbol across accounts, so fold the per-account
        # current values into one value-per-symbol map.
        value_by_symbol = self._value_by_symbol(positions)
        exposures = await self._exposures(
            value_by_symbol, portfolio.current_value, user_id
        )
        catalyst_exposures = build_catalyst_clusters(
            await catalyst_symbol_map(self.db),
            value_by_symbol,
            portfolio.current_value,
        )
        alerts = await self.active_alerts(user_id)
        triggers = await self._recent_triggers(user_id)
        targets = await self.watchlist_targets(user_id)
        theses = await self.watchlist_theses(user_id)
        events = await self._upcoming_events(user_id)
        handoffs = [
            PackHandoff(
                received_at=r.created_at,
                source=r.source,
                summary=r.summary,
                applied_count=r.applied_count,
                skipped_count=r.skipped_count,
                flagged_count=r.flagged_count,
            )
            for r in await self.handoff_service.recent(user_id, limit=5)
        ]
        lessons = [
            PackLesson(
                symbol=les.symbol,
                thesis_outcome=les.thesis_outcome.value,
                lesson=les.lesson,
                tags=les.tags,
                recorded_at=les.created_at,
            )
            for les in await self.lesson_service.recent_lessons(user_id, limit=20)
        ]
        playbook_triggers = await TriggerService(self.db, user_id).list_triggers()
        own_alert_ids = await self._owned_alert_ids(
            {a.id for t in playbook_triggers for a in t.alerts}, user_id
        )
        playbook = [
            PackPlaybookTrigger(
                id=t.id,
                name=t.name,
                rule=t.rule,
                action=t.action,
                tier=t.tier,
                status=t.status.value,
                # None on executed triggers - closed history has no live signal
                signal=t.signal.value if t.signal else None,
                linked_alert_ids=sorted(
                    a.id for a in t.alerts if a.id in own_alert_ids
                ),
                executed_at=t.executed_at,
            )
            for t in playbook_triggers
        ]

        return ContextPack(
            generated_at=datetime.now(timezone.utc),
            positions=positions,
            portfolio_value=portfolio.current_value,
            total_invested=portfolio.total_invested,
            exposures=exposures,
            catalyst_exposures=catalyst_exposures,
            active_alerts=alerts,
            recent_triggers=triggers,
            watchlist_targets=targets,
            watchlist_theses=theses,
            upcoming_events=events,
            triggers=playbook,
            recent_handoffs=handoffs,
            lessons=lessons,
            trade_summary=PackTradeSummary(
                total_trades=performance.metrics.total_trades,
                win_rate=performance.metrics.win_rate,
                profit_factor=performance.metrics.profit_factor,
                total_realized_pnl=portfolio.total_realized_pnl,
                total_unrealized_pnl=portfolio.total_unrealized_pnl,
            ),
            unsupported_features=UNSUPPORTED_FEATURES,
        )

    @staticmethod
    def _value_by_symbol(
        positions: list[PackPosition],
    ) -> dict[str, Decimal | None]:
        """Fold per-account positions into one current value per symbol."""
        value_by_symbol: dict[str, Decimal | None] = {}
        for p in positions:
            if p.current_value is not None:
                value_by_symbol[p.symbol] = (
                    value_by_symbol.get(p.symbol) or Decimal("0")
                ) + p.current_value
            else:
                value_by_symbol.setdefault(p.symbol, None)
        return value_by_symbol

    async def _exposures(
        self,
        value_by_symbol: dict[str, Decimal | None],
        portfolio_value: Decimal | None,
        user_id: UUID | None = None,
    ) -> list[PackExposure]:
        """Position value per theme watchlist (overlapping by design)."""
        if not value_by_symbol:
            return []

        stmt = (
            select(Watchlist.name, Equity.symbol)
            .join(WatchlistItem, WatchlistItem.watchlist_id == Watchlist.id)
            .join(Equity, Equity.id == WatchlistItem.equity_id)
            .where(Watchlist.is_default.is_(False))
        )
        if user_id is not None:
            stmt = stmt.where(
                or_(Watchlist.user_id == user_id, Watchlist.user_id.is_(None))
            )
        result = await self.db.execute(stmt)

        themes: dict[str, list[str]] = {}
        for wl_name, symbol in result.all():
            if symbol in value_by_symbol:
                themes.setdefault(wl_name, []).append(symbol)

        exposures = []
        for theme, symbols in sorted(themes.items()):
            values = [
                value_by_symbol[s] for s in symbols if value_by_symbol[s] is not None
            ]
            value = sum(values, Decimal("0")) if values else None
            pct = (
                (value / portfolio_value * 100).quantize(Decimal("0.1"))
                if value is not None and portfolio_value
                else None
            )
            exposures.append(
                PackExposure(
                    theme=theme,
                    symbols=sorted(symbols),
                    value=value,
                    percent_of_portfolio=pct,
                )
            )
        return exposures

    async def active_alerts(self, user_id: UUID | None = None) -> list[PackAlert]:
        stmt = (
            select(Alert)
            .options(selectinload(Alert.equity), selectinload(Alert.ratio))
            .where(Alert.is_active.is_(True))
            .order_by(Alert.name)
        )
        if user_id is not None:
            stmt = stmt.where(Alert.user_id == user_id)
        result = await self.db.execute(stmt)
        alerts = result.scalars().all()

        packed: list[PackAlert] = []
        recently = datetime.now(timezone.utc) - timedelta(days=2)
        for a in alerts:
            symbol = a.equity.symbol if a.equity else (a.ratio.name if a.ratio else "?")
            distance: Decimal | None = None
            threshold = Decimal(str(a.threshold_value))
            last = Decimal(str(a.last_checked_value)) if a.last_checked_value else None
            # No single threshold for percent conditions or entry zones
            # (zone alerts store 0; their distances live on watchlist_targets)
            no_distance = (
                a.condition_type.startswith("percent")
                or a.condition_type == "entry_zone"
            )
            # Same staleness rule as the trigger playbook, deliberately: the
            # documented workflow cross-checks a trigger's rungs against this
            # list, so the two surfaces must not disagree about the same alert.
            stale = _is_stale(a)
            if last and last != 0 and not no_distance and not stale:
                distance = ((threshold - last) / last * 100).quantize(Decimal("0.01"))

            if a.last_triggered_at and a.last_triggered_at >= recently:
                status = "triggered_recently"
            elif distance is not None and abs(distance) <= APPROACHING_THRESHOLD_PCT:
                status = "approaching"
            else:
                status = "armed"

            packed.append(
                PackAlert(
                    id=a.id,
                    name=a.name,
                    symbol=symbol,
                    condition_type=a.condition_type,
                    threshold_value=threshold,
                    comparison_period=a.comparison_period,
                    last_checked_value=last,
                    last_checked_at=a.last_checked_at,
                    distance_percent=distance,
                    status=status,
                    last_triggered_at=a.last_triggered_at,
                    notes=a.notes,
                )
            )
        return packed

    async def _recent_triggers(
        self, user_id: UUID | None = None, days: int = 7
    ) -> list[PackTrigger]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        stmt = (
            select(AlertHistory)
            .options(selectinload(AlertHistory.alert).selectinload(Alert.equity))
            .where(AlertHistory.triggered_at >= since)
            .order_by(AlertHistory.triggered_at.desc())
            .limit(20)
        )
        if user_id is not None:
            stmt = stmt.join(Alert, AlertHistory.alert_id == Alert.id).where(
                Alert.user_id == user_id
            )
        result = await self.db.execute(stmt)
        return [
            PackTrigger(
                alert_id=h.alert_id,
                alert_name=h.alert.name,
                symbol=h.alert.equity.symbol if h.alert.equity else None,
                triggered_at=h.triggered_at,
                triggered_value=Decimal(str(h.triggered_value)),
                threshold_value=Decimal(str(h.threshold_value)),
            )
            for h in result.scalars().all()
        ]

    async def watchlist_targets(
        self, user_id: UUID | None = None
    ) -> list[PackWatchlistItem]:
        """Items with a target price or entry zones, plus status vs the latest close.

        An item has zones only when entry_zones is a non-empty JSON array. SQL
        NULL, JSON null and [] all mean "no zones": rows written before the
        column stored absent zones as SQL NULL hold JSON null, and ``IS NOT
        NULL`` counts that as a value.
        """
        # The CASE keeps jsonb_array_length away from non-arrays, which it rejects.
        zone_count = case(
            (
                func.jsonb_typeof(WatchlistItem.entry_zones) == "array",
                func.jsonb_array_length(WatchlistItem.entry_zones),
            ),
            else_=0,
        )
        stmt = (
            select(WatchlistItem, Watchlist.name, Equity)
            .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
            .join(Equity, Equity.id == WatchlistItem.equity_id)
            .where(
                or_(
                    WatchlistItem.target_price.is_not(None),
                    zone_count > 0,
                )
            )
            .order_by(Watchlist.name, Equity.symbol)
        )
        if user_id is not None:
            stmt = stmt.where(
                or_(Watchlist.user_id == user_id, Watchlist.user_id.is_(None))
            )
        result = await self.db.execute(stmt)
        rows = result.all()

        packed: list[PackWatchlistItem] = []
        for item, wl_name, equity in rows:
            latest = (
                await self.db.execute(
                    select(PriceHistory.close, PriceHistory.timestamp)
                    .where(PriceHistory.equity_id == equity.id)
                    .order_by(PriceHistory.timestamp.desc())
                    .limit(1)
                )
            ).first()
            # The close and its timestamp come from the same row, or both
            # stay null: a close without its time reads as fresh when it isn't.
            close = Decimal(str(latest.close)) if latest is not None else None
            close_at = latest.timestamp if latest is not None else None
            target = (
                Decimal(str(item.target_price))
                if item.target_price is not None
                else None
            )
            pct = (
                ((target - close) / close * 100).quantize(Decimal("0.1"))
                if close and target is not None
                else None
            )
            packed.append(
                PackWatchlistItem(
                    id=item.id,
                    symbol=equity.symbol,
                    watchlist=wl_name,
                    target_price=target,
                    latest_close=close,
                    latest_close_at=close_at,
                    percent_to_target=pct,
                    entry_zones=build_zone_statuses(
                        close, parse_zones(item.entry_zones)
                    ),
                    thesis=item.thesis,
                )
            )
        return packed

    async def watchlist_theses(
        self, user_id: UUID | None = None
    ) -> list[PackWatchlistThesis]:
        """Every item with a thesis, whether or not it has a target or zones.

        watchlist_targets is for items with a target price or entry zones,
        so it cannot be relied on to carry every thesis. Same ownership scope
        as watchlist_targets.
        """
        stmt = (
            select(
                WatchlistItem.id, WatchlistItem.thesis, Watchlist.name, Equity.symbol
            )
            .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
            .join(Equity, Equity.id == WatchlistItem.equity_id)
            .where(WatchlistItem.thesis.is_not(None))
            .order_by(Watchlist.name, Equity.symbol, WatchlistItem.id)
        )
        if user_id is not None:
            stmt = stmt.where(
                or_(Watchlist.user_id == user_id, Watchlist.user_id.is_(None))
            )
        result = await self.db.execute(stmt)
        return [
            PackWatchlistThesis(
                id=item_id, symbol=symbol, watchlist=wl_name, thesis=thesis
            )
            for item_id, thesis, wl_name, symbol in result.all()
            if thesis.strip()
        ]

    async def _owned_alert_ids(
        self, alert_ids: set[int], user_id: UUID | None
    ) -> set[int]:
        """The subset of ``alert_ids`` the user owns.

        A legacy trigger (no owner) is listed for every user and may link to
        several users' alerts; the pack must name only the requester's.
        """
        if not alert_ids or user_id is None:
            return alert_ids
        result = await self.db.execute(
            select(Alert.id).where(Alert.id.in_(alert_ids), Alert.user_id == user_id)
        )
        return set(result.scalars().all())

    async def _upcoming_events(self, user_id: UUID) -> list[PackEvent]:
        response = await self.event_service.get_upcoming_events(
            days_ahead=14, user_id=user_id, limit=30
        )
        today = date.today()
        return [
            PackEvent(
                title=e.title,
                event_type=e.event_type.value if e.event_type else "custom",
                event_date=e.event_date,
                event_time=e.event_time,
                importance=e.importance.value if e.importance else "medium",
                symbol=e.equity.symbol if e.equity else None,
                days_away=(e.event_date - today).days,
            )
            for e in response.events
        ]


def render_markdown(pack: ContextPack) -> str:
    """Render a pack as compact markdown for pasting into an AI conversation."""

    def money(v: Decimal | None) -> str:
        return f"${v:,.2f}" if v is not None else "?"

    def pct(v: Decimal | None) -> str:
        return f"{v:+.1f}%" if v is not None else "?"

    lines: list[str] = [
        f"# IC Context Pack (v{pack.schema_version}, actions v{pack.advisor_actions_version})",
        f"Generated: {pack.generated_at.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"## Portfolio - {money(pack.portfolio_value)} "
        f"(invested {money(pack.total_invested)}, "
        f"unrealized {money(pack.trade_summary.total_unrealized_pnl)}, "
        f"realized {money(pack.trade_summary.total_realized_pnl)})",
    ]
    for p in pack.positions:
        acct = f" [{p.account}]" if p.account else ""
        lines.append(
            f"- {p.symbol}{acct}: {p.quantity} @ {money(p.avg_cost_basis)} avg, "
            f"now {money(p.current_price)} ({pct(p.unrealized_pnl_percent)})"
        )

    if pack.exposures:
        lines += ["", "## Theme exposure (overlapping)"]
        for e in pack.exposures:
            share = (
                f" ({e.percent_of_portfolio}% of portfolio)"
                if e.percent_of_portfolio is not None
                else ""
            )
            lines.append(
                f"- {e.theme}: {money(e.value)}{share} - {', '.join(e.symbols)}"
            )

    if pack.catalyst_exposures:
        lines += ["", "## Catalyst-cluster exposure (overlapping)"]
        for c in pack.catalyst_exposures:
            share = (
                f" ({c.percent_of_portfolio}% of portfolio)"
                if c.percent_of_portfolio is not None
                else ""
            )
            lines.append(
                f"- {c.catalyst}: {money(c.value)}{share} - "
                f"{', '.join(c.symbols)} ({c.position_count} held)"
            )

    lines += ["", f"## Active alerts ({len(pack.active_alerts)})"]
    for a in pack.active_alerts:
        dist = (
            f", {a.distance_percent:+.1f}% away"
            if a.distance_percent is not None
            else ""
        )
        lines.append(
            f"- [{a.status}] {a.name} (last {a.last_checked_value or '?'}{dist})"
        )

    if pack.recent_triggers:
        lines += ["", "## Triggered in the last 7 days"]
        for t in pack.recent_triggers:
            lines.append(
                f"- {t.triggered_at.strftime('%m-%d')} {t.alert_name} "
                f"@ {t.triggered_value}"
            )

    if pack.watchlist_targets:
        lines += ["", "## Watchlist targets & entry zones"]
        for w in pack.watchlist_targets:
            if w.target_price is not None:
                lines.append(
                    f"- {w.symbol} ({w.watchlist}): target {money(w.target_price)}, "
                    f"close {money(w.latest_close)} ({pct(w.percent_to_target)} to target)"
                )
            else:
                lines.append(
                    f"- {w.symbol} ({w.watchlist}): close {money(w.latest_close)}"
                )
            for z in w.entry_zones:
                if z.low is not None and z.high is not None:
                    band = f"{money(z.low)}-{money(z.high)}"
                elif z.high is not None:
                    band = f"<= {money(z.high)}"
                else:
                    band = f">= {money(z.low)}"
                dist = (
                    f", {z.distance_percent:+.1f}% to entry"
                    if z.distance_percent is not None
                    else ""
                )
                lines.append(f"  - zone [{z.status}] {z.tier}: {band}{dist}")

    if pack.upcoming_events:
        lines += ["", "## Next 14 days"]
        for ev in pack.upcoming_events:
            sym = f" [{ev.symbol}]" if ev.symbol else ""
            lines.append(
                f"- {ev.event_date} (+{ev.days_away}d, {ev.importance}){sym} {ev.title}"
            )

    if pack.triggers:
        lines += ["", "## Trigger playbook (standing orders)"]
        for t in pack.triggers:
            tier = f" [{t.tier}]" if t.tier else ""
            # A non-active trigger has no signal; render its status alone
            # rather than the literal "None/executed".
            state = f"{t.signal}/{t.status}" if t.signal else t.status
            lines.append(f"- [{state}]{tier} {t.name}: IF {t.rule} THEN {t.action}")

    if pack.recent_handoffs:
        lines += ["", "## Recent handoff receipts"]
        for h in pack.recent_handoffs:
            lines.append(
                f"- {h.received_at.strftime('%m-%d')} [{h.source}] {h.summary} "
                f"(applied {h.applied_count}, skipped {h.skipped_count}, "
                f"flagged {h.flagged_count})"
            )

    if pack.lessons:
        lines += ["", "## Lessons learned (newest first)"]
        for les in pack.lessons:
            tags = f" [{', '.join(les.tags)}]" if les.tags else ""
            lines.append(
                f"- {les.recorded_at.strftime('%m-%d')} {les.symbol} "
                f"({les.thesis_outcome}){tags}: {les.lesson}"
            )

    ts = pack.trade_summary
    lines += [
        "",
        f"## Trading record: {ts.total_trades} trades, "
        f"win rate {ts.win_rate if ts.win_rate is not None else '?'}, "
        f"profit factor {ts.profit_factor if ts.profit_factor is not None else '?'}",
        "",
        f"Unsupported (do not emit handoff actions for): "
        f"{', '.join(pack.unsupported_features)}",
    ]
    return "\n".join(lines)
