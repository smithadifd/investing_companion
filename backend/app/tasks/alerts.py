"""Celery tasks for alert monitoring and notifications."""

import logging
from datetime import datetime, timezone

from app.db.session import AsyncSessionLocal
from app.services.alert import AlertService
from app.services.notifications.discord import discord_service
from app.tasks.celery_app import celery_app
from app.tasks.locks import redis_lease
from app.tasks.utils import run_async

logger = logging.getLogger(__name__)

# Best-effort lease so two beats can't evaluate the whole book at once. TTL >
# the 5-minute cadence's expected runtime; it auto-expires if a worker dies.
_CHECK_LOCK_KEY = "lock:alerts.check_all_alerts"
_CHECK_LOCK_TTL = 290


@celery_app.task(name="alerts.check_all_alerts")
def check_all_alerts():
    """
    Check all active alerts and enqueue notifications for triggered ones.

    Evaluation only records triggers and enqueues outbox rows; the actual
    Discord send is drained by ``deliver_pending_notifications``. A per-task
    lease keeps two overlapping beats from double-evaluating the book (the
    outbox's per-row lease + idempotency key make delivery safe regardless).

    This task is scheduled to run periodically via Celery Beat.
    """
    logger.info("Starting alert check task")

    async def _check():
        async with AsyncSessionLocal() as session:
            service = AlertService(session)
            result = await service.check_all_active_alerts()
            return result

    try:
        with redis_lease(_CHECK_LOCK_KEY, _CHECK_LOCK_TTL) as acquired:
            if not acquired:
                logger.info(
                    "alerts.check_all_alerts already running elsewhere; skipping"
                )
                return {"skipped": "locked"}
            result = run_async(_check())
        logger.info(
            f"Alert check complete: {result['checked']} checked, "
            f"{result['triggered']} triggered, {result['errors']} errors"
        )
        return result
    except Exception as e:
        logger.error(f"Error in alert check task: {e}", exc_info=True)
        raise


@celery_app.task(
    bind=True,
    name="alerts.deliver_pending_notifications",
    acks_late=True,
    max_retries=3,
    default_retry_delay=30,
)
def deliver_pending_notifications(self):
    """Drain the alert-delivery outbox: claim pending rows and send them.

    Delivery is AT-LEAST-ONCE with a bounded (<= max_attempts) duplicate
    window: Discord has no receiver dedup, so a crash after a successful POST
    but before the delivered-commit re-sends once the lease expires. That
    tradeoff is deliberate — never drop a price alert is worth a rare, bounded
    duplicate. The claim leases ONE GROUP at a time immediately before its
    single send (every row a group covers is delivered by one batched Discord
    embed — see ``AlertService.deliver_pending``), so this is safe
    to run on a short cadence, safe under any worker concurrency (FOR UPDATE
    SKIP LOCKED), and safe to redeliver on worker loss (``acks_late``). A
    reaper first sweeps rows stranded ``pending`` with
    exhausted retries to a terminal ``failed`` state, so nothing is lost. On an
    unexpected error the task retries with backoff.
    """

    async def _deliver():
        async with AsyncSessionLocal() as session:
            service = AlertService(session)
            reaped = await service.reap_stranded_deliveries()
            result = await service.deliver_pending()
            if reaped:
                result["reaped"] = reaped
            return result

    try:
        result = run_async(_deliver())
        if result.get("claimed") or result.get("reaped"):
            logger.info(f"Alert delivery drain: {result}")
        return result
    except Exception as e:
        logger.error(f"Error draining alert deliveries: {e}", exc_info=True)
        raise self.retry(exc=e)


@celery_app.task(name="alerts.check_single_alert")
def check_single_alert(alert_id: int):
    """
    Check a single alert by ID.

    Useful for on-demand checking or testing.
    """
    logger.info(f"Checking single alert: {alert_id}")

    async def _check():
        from sqlalchemy import select
        from app.db.models.alert import Alert

        async with AsyncSessionLocal() as session:
            service = AlertService(session)
            stmt = select(Alert).where(Alert.id == alert_id)
            result = await session.execute(stmt)
            alert = result.scalar_one_or_none()

            if not alert:
                return {"error": f"Alert {alert_id} not found"}

            was_triggered, error = await service.process_alert(alert)
            return {
                "alert_id": alert_id,
                "triggered": was_triggered,
                "error": error,
            }

    try:
        result = run_async(_check())
        logger.info(f"Single alert check result: {result}")
        return result
    except Exception as e:
        logger.error(f"Error checking alert {alert_id}: {e}", exc_info=True)
        raise


@celery_app.task(name="alerts.send_morning_pulse")
def send_morning_pulse():
    """Send morning pulse notification with futures, overnight moves, calendar, and movers."""
    logger.info("Sending morning pulse notification")

    async def _send():
        from datetime import timedelta

        from sqlalchemy import func, select

        from app.db.models.alert import Alert, AlertHistory
        from app.services.data_providers import get_extended_quote_provider
        from app.services.data_providers.yahoo import YahooFinanceProvider
        from app.services.economic_event import EconomicEventService
        from app.services.extended_movers import collect_extended_movers
        from app.services.needs_attention import (
            build_needs_attention,
            format_needs_attention_lines,
        )
        from app.services.catalysts import get_catalyst_lines
        from app.services.notifications.formatters import (
            MorningData,
            format_morning_pulse,
        )
        from app.services.watchlist import WatchlistService

        yahoo = YahooFinanceProvider()

        async with AsyncSessionLocal() as session:
            # --- Futures ---
            futures_data: dict[str, dict] = {}
            for symbol in ("ES=F", "NQ=F", "RTY=F"):
                try:
                    q = await yahoo.get_quote(symbol)
                    if q and q.change_percent is not None:
                        futures_data[symbol] = {
                            "price": float(q.price),
                            "change_percent": float(q.change_percent),
                        }
                except Exception as e:
                    logger.warning(f"Failed to fetch {symbol}: {e}")

            # --- VIX and 10Y ---
            vix_data: dict = {}
            ten_year_data: dict = {}
            try:
                q = await yahoo.get_quote("^VIX")
                if q:
                    vix_data = {"price": float(q.price), "change": float(q.change or 0)}
            except Exception as e:
                logger.warning(f"Failed to fetch VIX: {e}")
            try:
                q = await yahoo.get_quote("^TNX")
                if q:
                    ten_year_data = {
                        "price": float(q.price),
                        "change": float(q.change or 0),
                    }
            except Exception as e:
                logger.warning(f"Failed to fetch 10Y: {e}")

            # --- Overnight moves ---
            overnight_symbols = [
                ("GC=F", "Gold"),
                ("SI=F", "Silver"),
                ("DX-Y.NYB", "Dollar (DXY)"),
                ("CL=F", "Crude"),
                ("NG=F", "Nat Gas"),
                ("VEA", "VEA"),
                ("VWO", "VWO"),
            ]
            overnight_moves: list[dict] = []
            for symbol, name in overnight_symbols:
                try:
                    q = await yahoo.get_quote(symbol)
                    if q and q.change_percent is not None:
                        overnight_moves.append(
                            {
                                "name": name,
                                "symbol": symbol,
                                "change_percent": float(q.change_percent),
                                "price": float(q.price),
                            }
                        )
                except Exception as e:
                    logger.warning(f"Failed to fetch {symbol}: {e}")

            # --- Today's calendar events ---
            event_service = EconomicEventService(session)
            today_result = await event_service.get_upcoming_events(
                days_ahead=1,
                user_id=None,
                limit=15,
            )
            calendar_events = [
                {
                    "event_time": e.event_time,
                    "title": e.title,
                    "importance": e.importance.value if e.importance else "medium",
                    "event_type": e.event_type.value if e.event_type else "",
                    "symbol": e.equity.symbol if e.equity else None,
                }
                for e in today_result.events
                if (e.importance and e.importance.value in ("medium", "high"))
            ]

            # --- Pre-market movers from watchlists (extended-hours quotes) ---
            # Regular watchlist quotes at 8am ET are yesterday's close, so the
            # movers come from get_extended_quote. When there's no pre-market
            # data (weekend, holiday), the section degrades to honest at-close
            # values and the formatter labels it "AT CLOSE" via movers_session.
            watchlist_service = WatchlistService(session)
            all_watchlists = await watchlist_service.list_watchlists()
            watchlist_symbols: list[str] = []
            for wl_summary in all_watchlists:
                wl = await watchlist_service.get_watchlist(
                    wl_summary.id, include_quotes=False
                )
                if not wl:
                    continue
                watchlist_symbols.extend(item.equity.symbol for item in wl.items)
            # Yahoo, unless this server opted Schwab into the quote role
            extended_provider = await get_extended_quote_provider(session)
            try:
                premarket_movers, movers_session = await collect_extended_movers(
                    watchlist_symbols, extended_provider, target_session="pre"
                )
            finally:
                provider_close = getattr(extended_provider, "aclose", None)
                if provider_close:
                    await provider_close()

            # --- Alert stats ---
            active_count = (
                await session.scalar(
                    select(func.count(Alert.id)).where(Alert.is_active == True)  # noqa: E712
                )
                or 0
            )
            # Triggered since previous close (21:30 UTC yesterday = 4:30 PM ET)
            yesterday_close = datetime.now(timezone.utc).replace(
                hour=21, minute=30, second=0, microsecond=0
            ) - timedelta(days=1)
            triggered_overnight = (
                await session.scalar(
                    select(func.count(AlertHistory.id)).where(
                        AlertHistory.triggered_at >= yesterday_close
                    )
                )
                or 0
            )

            # --- Needs attention: decisions first, data second ---
            # Shared with GET /api/v1/dashboard/needs-attention so the pulse
            # and the dashboard can never drift apart.
            needs_attention: list[str] = []
            try:
                items = await build_needs_attention(session)
                needs_attention = format_needs_attention_lines(items)
            except Exception as e:
                logger.warning(f"Failed to build needs-attention section: {e}")

            # --- Catalysts: News & Catalyst agent context ---
            # Advisory-only read of news_items scored by agents.news_catalyst_run
            # (app/services/agents/news_catalyst.py). A failure here degrades to
            # an absent catalysts field (pulse renders as if the agent never
            # ran) rather than blocking the rest of the pulse.
            catalysts: dict[str, str] = {}
            unavailable_sections: list[str] = []
            try:
                catalyst_symbols = list(dict.fromkeys(watchlist_symbols))
                catalysts = await get_catalyst_lines(session, catalyst_symbols)
            except Exception as e:
                logger.warning(f"Failed to build catalysts section: {e}")
                unavailable_sections.append("catalysts")

            # --- Build and send ---
            data = MorningData(
                futures=futures_data,
                vix=vix_data,
                ten_year=ten_year_data,
                overnight_moves=overnight_moves,
                calendar_events=calendar_events,
                premarket_movers=premarket_movers,
                movers_session=movers_session,
                active_alerts=active_count,
                triggered_overnight=triggered_overnight,
                needs_attention=needs_attention,
                catalysts=catalysts,
                unavailable_sections=unavailable_sections,
            )
            message = format_morning_pulse(data)
            success, error = await discord_service.send_plain_text(message)
            return {"success": success, "error": error, "length": len(message)}

    try:
        result = run_async(_send())
        logger.info(f"Morning pulse result: {result}")
        return result
    except Exception as e:
        logger.error(f"Error sending morning pulse: {e}", exc_info=True)
        raise


async def _build_eod_catalysts(session, watchlist_symbols: list[str]):
    """Dedup ``watchlist_symbols`` and fetch catalyst lines for the EOD wrap.

    Mirrors ``send_morning_pulse``'s catalyst step: the same
    advisory-only read of ``news_items`` scored by the News & Catalyst agent
    (``app/services/agents/news_catalyst.py``), so a slow news day - or an
    agent that has never run - degrades to an absent ``catalysts`` field
    (wrap renders as if the agent never ran) rather than blocking the rest
    of the wrap. A query failure is caught here and reported via
    ``unavailable_sections`` instead of raising, same contract as the
    morning task's inline try/except.

    Extracted to a standalone function (mirrors ``_run_for_owner`` in
    ``app/tasks/agent_strategy.py``) so the dedup + query args + failure
    degradation are directly unit-testable without invoking the rest of
    ``send_eod_wrap``'s closure (Yahoo/Discord/watchlist calls).
    """
    from app.services.catalysts import get_catalyst_lines

    catalysts: dict[str, str] = {}
    unavailable_sections: list[str] = []
    # EOD's watchlist_symbols is built per-watchlist-item and can contain a
    # symbol more than once (same ticker in multiple watchlists) - dedup
    # before the query, same as morning's `catalyst_symbols`.
    catalyst_symbols = list(dict.fromkeys(watchlist_symbols))
    try:
        catalysts = await get_catalyst_lines(session, catalyst_symbols)
    except Exception:
        # Broad on purpose - the wrap must still send even if this advisory
        # read blows up (same breadth as the morning task's catalyst step).
        # But unlike morning's quiet warning, log the FULL traceback at
        # ERROR level: a programming defect (TypeError/AttributeError) in
        # this path must be loud in the logs instead of masquerading as
        # ordinary catalyst unavailability, while the section still
        # degrades gracefully via unavailable_sections.
        logger.exception("Failed to build EOD catalysts section")
        unavailable_sections.append("catalysts")
    return catalysts, unavailable_sections


@celery_app.task(name="alerts.send_eod_wrap")
def send_eod_wrap():
    """Send end-of-day wrap with market close, themes, positions, movers, alerts, tomorrow."""
    logger.info("Sending EOD wrap notification")

    async def _send():
        from datetime import date, timedelta

        from sqlalchemy import func, select
        from sqlalchemy.orm import selectinload

        from app.db.models.alert import Alert, AlertHistory
        from app.schemas.economic_event import EventFilters
        from app.services.data_providers import get_extended_quote_provider
        from app.services.data_providers.yahoo import YahooFinanceProvider
        from app.services.economic_event import EconomicEventService
        from app.services.extended_movers import collect_extended_movers, dedupe_movers
        from app.services.notifications.formatters import (
            AlertTrigger,
            EODData,
            ThemeData,
            format_eod_wrap,
            get_theme_emoji,
        )
        from app.services.watchlist import WatchlistService

        yahoo = YahooFinanceProvider()

        async with AsyncSessionLocal() as session:
            # --- Market close data ---
            market_data: dict[str, dict] = {}
            for symbol in ("SPY", "QQQ", "IWM", "^VIX", "^TNX", "DX-Y.NYB"):
                try:
                    q = await yahoo.get_quote(symbol)
                    if q:
                        market_data[symbol] = {
                            "price": float(q.price),
                            "change_percent": float(q.change_percent)
                            if q.change_percent
                            else 0,
                        }
                except Exception as e:
                    logger.warning(f"Failed to fetch {symbol}: {e}")

            # --- Theme performance + My positions ---
            watchlist_service = WatchlistService(session)
            all_watchlists = await watchlist_service.list_watchlists()
            themes: list[ThemeData] = []
            my_positions: list[dict] = []
            all_movers: list[dict] = []  # for big movers section

            watchlist_symbols: list[str] = []

            for wl_summary in all_watchlists:
                wl = await watchlist_service.get_watchlist(
                    wl_summary.id, include_quotes=True
                )
                if not wl:
                    continue

                positions = []
                for item in wl.items:
                    watchlist_symbols.append(item.equity.symbol)
                    if item.quote and item.quote.change_percent is not None:
                        pos = {
                            "symbol": item.equity.symbol,
                            "change_percent": float(item.quote.change_percent),
                        }
                        positions.append(pos)
                        all_movers.append(pos)

                if wl.is_default:
                    # This is "My Positions"
                    my_positions = positions
                elif positions:
                    themes.append(
                        ThemeData(
                            name=wl.name,
                            emoji=get_theme_emoji(wl.name),
                            positions=positions,
                        )
                    )

            # A ticker in N watchlists must print once, not N times
            all_movers = dedupe_movers(all_movers)

            # --- Post-market movers (extended-hours quotes) ---
            # Only shown when there is genuine post-market data; if the market
            # is closed the at-close moves are already the BIG MOVERS section,
            # so the fallback is dropped instead of relabeled.
            postmarket_movers: list[dict] = []
            try:
                # Yahoo, unless this server opted Schwab into the quote role
                extended_provider = await get_extended_quote_provider(session)
                try:
                    movers, post_session = await collect_extended_movers(
                        watchlist_symbols, extended_provider, target_session="post"
                    )
                finally:
                    provider_close = getattr(extended_provider, "aclose", None)
                    if provider_close:
                        await provider_close()
                if post_session == "post":
                    postmarket_movers = movers
            except Exception as e:
                logger.warning(f"Failed to build post-market movers: {e}")

            # --- Alert data ---
            today_start = datetime.now(timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            active_count = (
                await session.scalar(
                    select(func.count(Alert.id)).where(Alert.is_active == True)  # noqa: E712
                )
                or 0
            )

            # Get triggered alerts today with details
            stmt = (
                select(AlertHistory)
                .options(selectinload(AlertHistory.alert).selectinload(Alert.equity))
                .where(AlertHistory.triggered_at >= today_start)
                .order_by(AlertHistory.triggered_at.desc())
                .limit(5)
            )
            result = await session.execute(stmt)
            triggered_rows = result.scalars().all()

            alerts_triggered: list[AlertTrigger] = []
            for h in triggered_rows:
                alert = h.alert
                symbol = (
                    alert.equity.symbol
                    if alert.equity
                    else (alert.ratio.name if alert.ratio else "?")
                )
                cond = alert.condition_type
                threshold = float(h.threshold_value)
                if cond == "percent_from_high":
                    name = f"{symbol} -{threshold:.0f}% from high"
                elif "below" in cond or "down" in cond:
                    name = f"{symbol} < {threshold:.2f}"
                else:
                    name = f"{symbol} > {threshold:.2f}"
                alerts_triggered.append(
                    AlertTrigger(
                        name=name,
                        triggered_value=float(h.triggered_value),
                        notes=alert.notes,
                    )
                )

            # --- Standing triggers approaching their thresholds ---
            approaching: list[str] = []
            try:
                from app.services.context_pack import ContextPackService

                cp = ContextPackService(session)
                for a in await cp.active_alerts():
                    if a.status == "approaching":
                        approaching.append(
                            f"• {a.name} — {a.distance_percent:+.1f}% away"
                        )
            except Exception as e:
                logger.warning(f"Failed to build approaching section: {e}")

            # --- Trigger playbook: pre-committed decisions with live signal ---
            playbook_status: list[str] = []
            try:
                from app.services.trigger import TriggerService

                for t in await TriggerService(session).list_triggers():
                    if t.status.value == "active" and t.signal.value in (
                        "hit",
                        "approaching",
                    ):
                        action = t.action.strip().splitlines()[0]
                        if len(action) > 80:
                            action = action[:77] + "..."
                        playbook_status.append(
                            f"• [{t.signal.value.upper()}] {t.name} → {action}"
                        )
            except Exception as e:
                logger.warning(f"Failed to build playbook section: {e}")

            # --- Tomorrow's calendar ---
            event_service = EconomicEventService(session)
            tomorrow = date.today() + timedelta(days=1)
            # Skip weekends
            if tomorrow.weekday() == 5:  # Saturday
                tomorrow += timedelta(days=2)
            elif tomorrow.weekday() == 6:  # Sunday
                tomorrow += timedelta(days=1)

            filters = EventFilters(
                start_date=tomorrow,
                end_date=tomorrow,
                include_past=False,
            )
            tomorrow_events_raw = await event_service.list_events(
                filters=filters,
                user_id=None,
                limit=10,
            )
            tomorrow_events = [
                {
                    "event_time": e.event_time,
                    "title": e.title,
                    "importance": e.importance.value if e.importance else "medium",
                    "event_type": e.event_type.value if e.event_type else "",
                    "symbol": e.equity.symbol if e.equity else None,
                }
                for e in tomorrow_events_raw
                if (e.importance and e.importance.value in ("medium", "high"))
            ]

            # --- Catalysts: morning-pulse context mirrored for the EOD wrap ---
            catalysts, unavailable_sections = await _build_eod_catalysts(
                session, watchlist_symbols
            )

            # --- Build and send ---
            data = EODData(
                market=market_data,
                themes=themes,
                my_positions=my_positions,
                big_movers=all_movers,
                postmarket_movers=postmarket_movers,
                alerts_triggered=alerts_triggered,
                active_alerts=active_count,
                approaching=approaching,
                playbook_status=playbook_status,
                tomorrow_events=tomorrow_events,
                catalysts=catalysts,
                unavailable_sections=unavailable_sections,
            )
            message = format_eod_wrap(data)
            success, error = await discord_service.send_plain_text(message)
            return {"success": success, "error": error, "length": len(message)}

    try:
        result = run_async(_send())
        logger.info(f"EOD wrap result: {result}")
        return result
    except Exception as e:
        logger.error(f"Error sending EOD wrap: {e}", exc_info=True)
        raise


@celery_app.task(name="alerts.check_notification_schedule")
def check_notification_schedule():
    """Check if it's time to send morning or EOD notifications.

    Runs every minute.  Reads configured send times from user settings,
    compares to current time, and fires the appropriate task if matched.
    Uses a "last sent date" key to prevent double-sends.
    """
    from zoneinfo import ZoneInfo

    async def _check():
        from app.services.settings import SettingsService

        ET = ZoneInfo("America/New_York")
        now_utc = datetime.now(timezone.utc)
        now_et = now_utc.astimezone(ET)

        # Skip weekends
        if now_et.weekday() >= 5:
            return {"skipped": "weekend"}

        current_hhmm = now_et.strftime("%H:%M")
        today_str = now_et.strftime("%Y-%m-%d")

        async with AsyncSessionLocal() as session:
            svc = SettingsService(session)
            morning_time = (
                await svc.get_setting(svc.MORNING_NOTIFICATION_TIME) or "08:00"
            )
            eod_time = await svc.get_setting(svc.EOD_NOTIFICATION_TIME) or "16:30"

            morning_last = (
                await svc.get_setting(svc.MORNING_NOTIFICATION_LAST_SENT) or ""
            )
            eod_last = await svc.get_setting(svc.EOD_NOTIFICATION_LAST_SENT) or ""

            sent: list[str] = []

            if current_hhmm == morning_time and morning_last != today_str:
                logger.info(f"Firing morning pulse at {current_hhmm} ET")
                send_morning_pulse.delay()
                await svc.set_setting(svc.MORNING_NOTIFICATION_LAST_SENT, today_str)
                sent.append("morning")

            if current_hhmm == eod_time and eod_last != today_str:
                logger.info(f"Firing EOD wrap at {current_hhmm} ET")
                send_eod_wrap.delay()
                # Daily advisor drop: publish the context pack to the outbox.
                # No-op unless an outbox is configured; shares the EOD window's
                # weekend-skip + once-per-day dedup.
                celery_app.send_task("export.publish_context_pack")
                await svc.set_setting(svc.EOD_NOTIFICATION_LAST_SENT, today_str)
                sent.append("eod")

            return {
                "time_et": current_hhmm,
                "morning_target": morning_time,
                "eod_target": eod_time,
                "sent": sent,
            }

    try:
        result = run_async(_check())
        if result.get("sent"):
            logger.info(f"Notification schedule: {result}")
        return result
    except Exception as e:
        logger.error(f"Error in notification schedule check: {e}", exc_info=True)
        raise
