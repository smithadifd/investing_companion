"""Celery application configuration."""

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings
from app.core.http_client_log import set_http_client_log_level

# Here, so that the worker, its pool processes and beat all have it.
set_http_client_log_level()

celery_app = Celery(
    "investing_companion",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

# Celery configuration
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=300,  # 5 minutes
    worker_prefetch_multiplier=1,
    result_expires=3600,  # 1 hour
    # --- Delivery reliability (alert outbox) ---
    # acks_late + reject_on_worker_lost: a task is only acked AFTER it finishes,
    # so a worker crash mid-run re-queues the message instead of dropping it.
    # Delivery is AT-LEAST-ONCE with a bounded (<= max_attempts) duplicate
    # window (Discord has no receiver dedup): a redelivered task claims one row
    # at a time (FOR UPDATE SKIP LOCKED + per-row lease), so it never double-
    # sends a row already in flight, and any worker concurrency is safe (no
    # need to pin a dedicated concurrency=1 delivery queue). The only duplicate
    # is the deliberate "crash after a successful send" case.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # visibility_timeout must exceed the delivery lease so a redelivered task
    # does not race a still-leased row.
    broker_transport_options={"visibility_timeout": 600},
)

# Celery Beat schedule for periodic tasks
# In demo mode: disable alerts and notifications (no webhook configured),
# but keep event refresh so calendar data stays current
if settings.DEMO_MODE:
    celery_app.conf.beat_schedule = {
        "refresh-watchlist-events-daily": {
            "task": "events.refresh_all_watchlist_events",
            "schedule": crontab(hour=22, minute=0),
        },
        # Keep the macro calendar self-healing from FRED (no-op without a key)
        "refresh-macro-calendar-daily": {
            "task": "events.refresh_macro_calendar",
            "schedule": crontab(hour=7, minute=30),
        },
    }
else:
    celery_app.conf.beat_schedule = {
        # Check all active alerts every 5 minutes
        "check-alerts-every-5-minutes": {
            "task": "alerts.check_all_alerts",
            "schedule": 300.0,  # 5 minutes in seconds
        },
        # Drain the alert-delivery outbox every 30s: reap stranded rows, then
        # claim-and-send one row at a time (per-row lease + bounded retry).
        # Decoupled from evaluation so a send failure never rolls back the
        # trigger record. Interval must stay below the delivery lease
        # (DELIVERY_LEASE_SECONDS) so a live lease is never mistaken for stale.
        "deliver-pending-alerts": {
            "task": "alerts.deliver_pending_notifications",
            "schedule": 30.0,
        },
        # Dynamic notification scheduler - checks configured send times every minute
        # Fires morning pulse and EOD wrap tasks when the time matches settings
        "check-notification-schedule": {
            "task": "alerts.check_notification_schedule",
            "schedule": 60.0,  # Every minute
        },
        # Refresh earnings/dividend events daily at 5 PM ET (10 PM UTC)
        # Runs after market close to get updated earnings dates
        "refresh-watchlist-events-daily": {
            "task": "events.refresh_all_watchlist_events",
            "schedule": crontab(hour=22, minute=0),
        },
        # Refresh the macro-release calendar (CPI/NFP/GDP/PCE) from FRED daily
        # at 7:30 UTC so moved dates self-heal before the morning pulse. No-op
        # when FRED_API_KEY is unset (seeded dates stay in place).
        "refresh-macro-calendar-daily": {
            "task": "events.refresh_macro_calendar",
            "schedule": crontab(hour=7, minute=30),
        },
        # Persist daily OHLCV bars after market close. Percent-change and
        # percent-from-high alerts read their reference values from this data.
        "sync-price-history-daily": {
            "task": "price_history.sync_all",
            "schedule": crontab(hour=21, minute=15),
        },
        # Nudge on Discord when Schwab INGESTION is at risk: the refresh token
        # nearing its 7-day expiry, or transaction sync having gone quiet long
        # enough to drift toward Schwab's unrecoverable 60-day history horizon
        # (#273 — the nag is about trade/position sync, not quotes). Daily at
        # 13:00 UTC (~9 AM ET) so reconnect reminders land in the morning. The
        # task name is deliberately unchanged from when it only watched expiry.
        "check-schwab-token-expiry-daily": {
            "task": "schwab.check_token_expiry",
            "schedule": crontab(hour=13, minute=0),
        },
        # Daily Strategy Brief agent (docs/issues/014): its own independent
        # crontab, deliberately NOT wired into check-notification-schedule's
        # per-user dynamic ET time above - that scheduler drives the morning
        # pulse only. Fixed at 11:30 UTC so the brief lands before the pulse's
        # 08:00 ET default. DST drift (not adjusted): 11:30 UTC is 06:30 ET in
        # winter (EST, UTC-5) and 07:30 ET in summer (EDT, UTC-4) - both still
        # comfortably ahead of 08:00 ET. Market holidays (not adjusted): the
        # agent still runs on a closed trading day; its context sources
        # degrade gracefully (empty quotes/events) rather than erroring, so
        # this is a low-value but harmless no-op-ish brief, not a crash.
        "strategy-brief-daily": {
            "task": "agents.strategy_brief_run",
            "schedule": crontab(minute=30, hour=11, day_of_week="mon-fri"),
        },
        # News & Catalyst advisory agent (docs/issues/014-intelligent-agents.md):
        # fetch + score watchlist news, feeding the morning pulse's catalyst
        # lines. Twice on weekdays, ~pre-market and ~pre-close ET. Fixed UTC
        # hours drift by an hour across DST rather than tracking ET exactly -
        # accepted for a "roughly pre-market/pre-close" cadence, not corrected
        # here. Quiet no-op when disabled/unkeyed/over budget (see
        # agents.guards.check_agent_preconditions); the 30-day retention prune
        # inside the task runs regardless.
        "news-catalyst-agent": {
            "task": "agents.news_catalyst_run",
            "schedule": crontab(minute=0, hour="10,20", day_of_week="mon-fri"),
        },
        # Trade Journal & Pattern Analysis weekly review (docs/issues/014 #2).
        # Monday 05:30 UTC (~00:30 ET EST / 01:30 ET EDT) - shortly AFTER the
        # ET week actually ends (Monday 00:00 ET), so compute_review_window()
        # always finds a fully-COMPLETED week to review rather than the week
        # still in progress: the
        # previous Sunday-22:00-UTC trigger fired while the week was still
        # live, missing Sunday-evening activity and never getting rerun after
        # the week actually closed - fixed on both sides, see
        # compute_review_window's docstring). DST shifts the exact ET
        # wall-clock time by an hour across the year - accepted, not
        # corrected here. The task itself is a quiet no-op when the agent is
        # disabled, unkeyed, or over budget.
        "trade-journal-weekly-review": {
            "task": "agents.trade_journal_run",
            "schedule": crontab(minute=30, hour=5, day_of_week="mon"),
        },
    }

# Auto-discover tasks from these modules
celery_app.autodiscover_tasks(["app.tasks"])
