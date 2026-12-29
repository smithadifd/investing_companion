"""Trigger playbook service - CRUD plus live signal derivation."""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.alert import Alert
from app.db.models.trigger import Trigger, TriggerAlertLink, TriggerLifecycle
from app.schemas.trigger import (
    TriggerAlertSummary,
    TriggerCreate,
    TriggerResponse,
    TriggerSignal,
    TriggerUpdate,
)

logger = logging.getLogger(__name__)

# Mirrors the context pack's "approaching" threshold
APPROACHING_THRESHOLD_PCT = Decimal("3")
# An alert fire within this window counts as the trigger being "hit"
HIT_WINDOW = timedelta(hours=48)
# How old ``last_checked_value`` may be before its distance is withheld.
# The check loop runs every 5 minutes, so a live alert is never near this;
# the margin is for provider outages and quiet weekends, not for normal lag.
# Anything past it is not "slightly behind", it is unattended.
STALE_AFTER = timedelta(hours=24)


def _is_stale(alert: Alert) -> bool:
    """Whether ``last_checked_value`` is too old to present as current.

    NULL ``last_checked_at`` counts as stale: the column was added after these
    rows existed and was deliberately not backfilled, because the write time of
    an existing value is unrecoverable and guessing it would stamp frozen
    prices as fresh. Active alerts fill it in on their next check.
    """
    if alert.last_checked_at is None:
        return True
    return datetime.now(timezone.utc) - alert.last_checked_at > STALE_AFTER


def _alert_distance(alert: Alert) -> Decimal | None:
    """Percent move from last checked value to threshold (None for percent conditions)."""
    # Percent conditions and entry zones have no single threshold to
    # measure against (zone alerts store 0)
    if (
        alert.condition_type.startswith("percent")
        or alert.condition_type == "entry_zone"
    ):
        return None
    if not alert.last_checked_value:
        return None
    # Nothing refreshes last_checked_value once an alert stops being checked,
    # so without this an inactive alert reports the distance it had at
    # deactivation forever - a rung "2.78% away" while price sits 11% past it
    # in the other direction (#259). No number beats a confident wrong one.
    if _is_stale(alert):
        return None
    last = Decimal(str(alert.last_checked_value))
    if last == 0:
        return None
    threshold = Decimal(str(alert.threshold_value))
    return ((threshold - last) / last * 100).quantize(Decimal("0.01"))


def derive_signal(alerts: list[Alert]) -> TriggerSignal:
    """Live signal for a trigger from its linked alerts.

    Every state below the first two is derived from ACTIVE alerts only. An
    inactive alert is not being evaluated by anything, so neither its fire
    history nor its frozen last value describes the present.
    """
    if not alerts:
        return TriggerSignal.UNWATCHED

    active = [a for a in alerts if a.is_active]
    if not active:
        # Linked but entirely silenced. Distinct from UNWATCHED (never wired
        # up) because this is a ladder the user deliberately built and which
        # has since gone dark - the more alarming of the two, and previously
        # indistinguishable from ARMED.
        return TriggerSignal.DISARMED

    now = datetime.now(timezone.utc)
    for a in active:
        if a.last_triggered_at and now - a.last_triggered_at <= HIT_WINDOW:
            return TriggerSignal.HIT
    for a in active:
        distance = _alert_distance(a)
        if distance is not None and abs(distance) <= APPROACHING_THRESHOLD_PCT:
            return TriggerSignal.APPROACHING
    return TriggerSignal.ARMED


class TriggerService:
    def __init__(self, db: AsyncSession, user_id: uuid.UUID | None = None) -> None:
        self.db = db
        self.user_id = user_id

    def _owned(self):
        """Ownership predicate: the caller's triggers plus legacy (NULL) rows.
        ``user_id is None`` is an unscoped system/background context. Returns
        None when unscoped.
        """
        if self.user_id is None:
            return None
        return or_(Trigger.user_id == self.user_id, Trigger.user_id.is_(None))

    def scope_query(self, stmt):
        predicate = self._owned()
        return stmt if predicate is None else stmt.where(predicate)

    async def list_triggers(
        self, include_retired: bool = False
    ) -> list[TriggerResponse]:
        stmt = (
            select(Trigger)
            .options(
                selectinload(Trigger.alert_links).selectinload(TriggerAlertLink.alert)
            )
            .order_by(Trigger.display_order, Trigger.id)
        )
        if not include_retired:
            stmt = stmt.where(Trigger.status != TriggerLifecycle.RETIRED.value)
        result = await self.db.execute(self.scope_query(stmt))
        return [self._to_response(t) for t in result.scalars().all()]

    async def get_trigger(self, trigger_id: int) -> TriggerResponse | None:
        trigger = await self._get(trigger_id)
        return self._to_response(trigger) if trigger else None

    async def create_trigger(self, data: TriggerCreate) -> TriggerResponse:
        trigger = Trigger(
            user_id=self.user_id,
            name=data.name,
            rule=data.rule,
            action=data.action,
            tier=data.tier,
            display_order=data.display_order,
            status=TriggerLifecycle.ACTIVE.value,
        )
        self.db.add(trigger)
        await self.db.flush()
        await self._set_alert_links(trigger, data.alert_ids)
        await self.db.commit()
        return await self.get_trigger(trigger.id)  # re-read with links loaded

    async def update_trigger(
        self, trigger_id: int, data: TriggerUpdate
    ) -> TriggerResponse | None:
        trigger = await self._get(trigger_id)
        if not trigger:
            return None
        for field in ("name", "rule", "action", "display_order"):
            value = getattr(data, field)
            if value is not None:
                setattr(trigger, field, value)
        # exclude_unset semantics so an explicit tier:null clears the tier
        # (omitted leaves it unchanged) - same lesson as alerts' confirm_checks
        if "tier" in data.model_fields_set:
            trigger.tier = data.tier
        if data.alert_ids is not None:
            await self._set_alert_links(trigger, data.alert_ids)
        await self.db.commit()
        return await self.get_trigger(trigger_id)

    async def delete_trigger(self, trigger_id: int) -> bool:
        trigger = await self._get(trigger_id)
        if not trigger:
            return False
        # One statement, not session.delete(): that would delete the loaded links
        # one by one first, and each would be recorded as a change of the entry.
        await self.db.execute(delete(Trigger).where(Trigger.id == trigger.id))
        await self.db.commit()
        return True

    async def execute_trigger(
        self, trigger_id: int, note: str | None = None
    ) -> TriggerResponse | None:
        """Mark a trigger executed - the user acted on the pre-committed plan."""
        trigger = await self._get(trigger_id)
        if not trigger:
            return None
        trigger.status = TriggerLifecycle.EXECUTED.value
        trigger.executed_at = datetime.now(timezone.utc)
        trigger.execution_note = note
        await self.db.commit()
        return await self.get_trigger(trigger_id)

    async def rearm_trigger(self, trigger_id: int) -> TriggerResponse | None:
        """Return an executed trigger to active.

        RETIRED is terminal: a retired trigger is closed history and cannot be
        rearmed - re-create it via ADD_TRIGGER instead. Raises ValueError so the
        caller surfaces a 422 rather than silently resurrecting a closed order.
        """
        trigger = await self._get(trigger_id)
        if not trigger:
            return None
        if trigger.status == TriggerLifecycle.RETIRED.value:
            raise ValueError("Cannot rearm a retired trigger; re-create it instead")
        trigger.status = TriggerLifecycle.ACTIVE.value
        trigger.executed_at = None
        trigger.execution_note = None
        await self.db.commit()
        return await self.get_trigger(trigger_id)

    async def retire_trigger(self, trigger_id: int) -> TriggerResponse | None:
        """Retire a trigger - the standing order no longer applies.

        Terminal lifecycle state. Retiring preserves the trigger as closed
        history (and its linked-alert record) rather than deleting it, so
        receipts and the playbook still resolve it. Linked alerts are left
        untouched: retiring a trigger does NOT silence the alerts that watched
        it - remove those with a separate REMOVE_ALERT if that's intended.
        """
        trigger = await self._get(trigger_id)
        if not trigger:
            return None
        trigger.status = TriggerLifecycle.RETIRED.value
        await self.db.commit()
        return await self.get_trigger(trigger_id)

    async def _get(self, trigger_id: int) -> Trigger | None:
        stmt = (
            select(Trigger)
            .options(
                selectinload(Trigger.alert_links).selectinload(TriggerAlertLink.alert)
            )
            .where(Trigger.id == trigger_id)
        )
        result = await self.db.execute(self.scope_query(stmt))
        return result.scalar_one_or_none()

    async def _set_alert_links(self, trigger: Trigger, alert_ids: list[int]) -> None:
        """Make ``alert_ids`` the trigger's links, validating the alerts exist.

        Only the difference is written: every link added or removed is recorded
        as a change. With a user, only links to that user's own alerts are
        compared: the user is not shown any other link, so those stay.
        """
        if alert_ids:
            alert_stmt = select(Alert.id).where(Alert.id.in_(alert_ids))
            # Only the caller's own alerts may be linked to their triggers
            if self.user_id is not None:
                alert_stmt = alert_stmt.where(Alert.user_id == self.user_id)
            result = await self.db.execute(alert_stmt)
            found = set(result.scalars().all())
            missing = set(alert_ids) - found
            if missing:
                raise ValueError(f"Unknown alert ids: {sorted(missing)}")
        # Write links via explicit delete+insert: assigning to the lazy
        # relationship would trigger a synchronous load (MissingGreenlet)
        link_stmt = select(TriggerAlertLink.alert_id).where(
            TriggerAlertLink.trigger_id == trigger.id
        )
        if self.user_id is not None:
            link_stmt = link_stmt.join(
                Alert, Alert.id == TriggerAlertLink.alert_id
            ).where(Alert.user_id == self.user_id)
        result = await self.db.execute(link_stmt)
        current = set(result.scalars().all())
        wanted = set(alert_ids)
        if current - wanted:
            await self.db.execute(
                delete(TriggerAlertLink).where(
                    TriggerAlertLink.trigger_id == trigger.id,
                    TriggerAlertLink.alert_id.in_(current - wanted),
                )
            )
        for aid in sorted(wanted - current):
            self.db.add(TriggerAlertLink(trigger_id=trigger.id, alert_id=aid))
        await self.db.flush()
        # These writes bypass ``trigger.alert_links``, and a commit does not
        # expire it: forget the loaded list so that the next read loads it again.
        self.db.expire(trigger, ["alert_links"])

    def shown_alerts(self, trigger: Trigger) -> list[Alert]:
        """The linked alerts an entry shows: the reader's own, or all without a user.

        This builds a new list: taking links out of ``trigger.alert_links``
        would delete them.
        """
        return [
            link.alert
            for link in trigger.alert_links
            if link.alert and self.user_id in (None, link.alert.user_id)
        ]

    def _to_response(self, trigger: Trigger) -> TriggerResponse:
        # The signal is derived from the same alerts as the list shows.
        alerts = self.shown_alerts(trigger)
        # Only a live standing order has a live signal. An executed or retired
        # trigger is closed history, and deriving one anyway had retired
        # trigger 9 reporting "armed" indefinitely (#259). None, not a value
        # that invites the reader to act on a decision already closed.
        signal = (
            derive_signal(alerts)
            if trigger.status == TriggerLifecycle.ACTIVE.value
            else None
        )
        return TriggerResponse(
            id=trigger.id,
            name=trigger.name,
            rule=trigger.rule,
            action=trigger.action,
            tier=trigger.tier,
            display_order=trigger.display_order,
            status=trigger.status,
            signal=signal,
            executed_at=trigger.executed_at,
            execution_note=trigger.execution_note,
            alerts=[
                TriggerAlertSummary(
                    id=a.id,
                    name=a.name,
                    is_active=a.is_active,
                    distance_percent=_alert_distance(a),
                    last_triggered_at=a.last_triggered_at,
                )
                for a in alerts
            ],
            created_at=trigger.created_at,
        )
