"""Pack 1.8: the markdown rendering is pinned to 1.7, and the sample pack cannot drift.

Pure tests, no database. Every value below is made up: invented tickers, invented
prices, invented theses. The sample pack in docs/api/fixtures is built from this
data, so it must never carry real holdings.

Regenerate the sample after a deliberate schema change, from backend/:

    python -m tests.test_services.test_context_pack_render_pin --write-sample
"""

import json
import sys
from pathlib import Path

from app.schemas.context_pack import (
    ADVISOR_ACTIONS_VERSION,
    SCHEMA_VERSION,
    ContextPack,
)
from app.services.context_pack import render_markdown

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
STORED_1_7_RENDERING = (
    BACKEND_DIR / "tests" / "fixtures" / "context_pack_v1_7_render.txt"
)
SAMPLE_PACK = REPO_ROOT / "docs" / "api" / "fixtures" / "context-pack-1.8.sample.json"


def synthetic_pack_data() -> dict:
    """A fixed, made-up pack that reaches every branch of the markdown renderer.

    It carries the 1.8 fields too. The stored 1.7 rendering was produced from this
    same data by the 1.7 code, whose models ignored the fields it did not know.
    """
    thesis_a = "Made-up thesis: sample demand recovers by mid-year."
    return {
        "generated_at": "2026-01-15T14:30:00Z",
        "positions": [
            {
                "symbol": "SMPLA",
                "name": "Sample Alpha Corp",
                "account": "Sample Taxable",
                "quantity": "40",
                "avg_cost_basis": "50.00",
                "current_price": "62.50",
                "current_value": "2500.00",
                "unrealized_pnl": "500.00",
                "unrealized_pnl_percent": "25.00",
                "realized_pnl": "0",
            },
            {
                "symbol": "SMPLB",
                "name": "Sample Beta Inc",
                "account": None,
                "quantity": "10",
                "avg_cost_basis": "120.00",
                "current_price": None,
                "current_value": None,
                "unrealized_pnl": None,
                "unrealized_pnl_percent": None,
                "realized_pnl": "35.00",
            },
        ],
        "portfolio_value": "2500.00",
        "total_invested": "3200.00",
        "exposures": [
            {
                "theme": "Sample Theme",
                "symbols": ["SMPLA", "SMPLB"],
                "value": "2500.00",
                "percent_of_portfolio": "100.0",
            },
            {
                "theme": "Unpriced Theme",
                "symbols": ["SMPLB"],
                "value": None,
                "percent_of_portfolio": None,
            },
        ],
        "catalyst_exposures": [
            {
                "catalyst": "sample catalyst",
                "symbols": ["SMPLA"],
                "value": "2500.00",
                "percent_of_portfolio": "100.0",
                "position_count": 1,
            },
            {
                "catalyst": "unpriced catalyst",
                "symbols": ["SMPLB"],
                "value": None,
                "percent_of_portfolio": None,
                "position_count": 1,
            },
        ],
        "active_alerts": [
            {
                "id": 101,
                "name": "SMPLA entry: < $60",
                "symbol": "SMPLA",
                "condition_type": "below",
                "threshold_value": "60.00",
                "comparison_period": None,
                "last_checked_value": "61.20",
                "last_checked_at": "2026-01-15T14:25:00Z",
                "distance_percent": "-1.96",
                "status": "approaching",
                "last_triggered_at": None,
                "notes": "First rung",
            },
            {
                "id": 102,
                "name": "SMPLB 5% drop",
                "symbol": "SMPLB",
                "condition_type": "percent_down",
                "threshold_value": "5",
                "comparison_period": "1d",
                "last_checked_value": None,
                "last_checked_at": None,
                "distance_percent": None,
                "status": "armed",
                "last_triggered_at": None,
                "notes": None,
            },
            {
                "id": 103,
                "name": "SMPLA breakout > $70",
                "symbol": "SMPLA",
                "condition_type": "above",
                "threshold_value": "70.00",
                "comparison_period": None,
                "last_checked_value": "61.20",
                "last_checked_at": "2026-01-15T14:25:00Z",
                "distance_percent": "14.38",
                "status": "triggered_recently",
                "last_triggered_at": "2026-01-14T15:00:00Z",
                "notes": None,
            },
        ],
        "recent_triggers": [
            {
                "alert_id": 103,
                "alert_name": "SMPLA breakout > $70",
                "symbol": "SMPLA",
                "triggered_at": "2026-01-14T15:00:00Z",
                "triggered_value": "70.40",
                "threshold_value": "70.00",
            },
        ],
        "watchlist_targets": [
            {
                "id": 201,
                "symbol": "SMPLA",
                "watchlist": "Sample Theme",
                "target_price": "75.00",
                "latest_close": "62.00",
                "latest_close_at": "2026-01-14T21:00:00Z",
                "percent_to_target": "21.0",
                "entry_zones": [
                    {
                        "tier": "Starter",
                        "low": "58",
                        "high": "60",
                        "status": "approaching",
                        "distance_percent": "-3.2",
                    },
                    {
                        "tier": "Aggressive",
                        "low": None,
                        "high": "52",
                        "status": "above",
                        "distance_percent": "-16.1",
                    },
                    {
                        "tier": "Breakout",
                        "low": "70",
                        "high": None,
                        "status": "below",
                        "distance_percent": None,
                    },
                ],
                "thesis": thesis_a,
            },
            {
                "id": 202,
                "symbol": "SMPLC",
                "watchlist": "Sample Theme",
                "target_price": None,
                "latest_close": None,
                "latest_close_at": None,
                "percent_to_target": None,
                "entry_zones": [
                    {
                        "tier": "Add",
                        "low": "10",
                        "high": "12",
                        "status": "unknown",
                        "distance_percent": None,
                    },
                ],
                "thesis": None,
            },
        ],
        "watchlist_theses": [
            {
                "id": 203,
                "symbol": "SMPLD",
                "watchlist": "Sample Ideas",
                "thesis": "Made-up thesis with no target or zones yet.",
            },
            {
                "id": 201,
                "symbol": "SMPLA",
                "watchlist": "Sample Theme",
                "thesis": thesis_a,
            },
        ],
        "upcoming_events": [
            {
                "title": "SMPLA earnings",
                "event_type": "earnings",
                "event_date": "2026-01-20",
                "event_time": "16:05:00",
                "importance": "high",
                "symbol": "SMPLA",
                "days_away": 5,
            },
            {
                "title": "Sample CPI release",
                "event_type": "cpi",
                "event_date": "2026-01-22",
                "event_time": None,
                "importance": "medium",
                "symbol": None,
                "days_away": 7,
            },
        ],
        "trade_summary": {
            "total_trades": 4,
            "win_rate": "50.0",
            "profit_factor": None,
            "total_realized_pnl": "35.00",
            "total_unrealized_pnl": "500.00",
        },
        "triggers": [
            {
                "id": 301,
                "name": "Sample add on dip",
                "rule": "SMPLA closes below 60",
                "action": "Add 10 shares",
                "tier": "starter",
                "status": "active",
                "signal": "approaching",
                "linked_alert_ids": [101],
                "executed_at": None,
            },
            {
                "id": 302,
                "name": "Sample trim",
                "rule": "SMPLA trades above 70",
                "action": "Trim a third",
                "tier": None,
                "status": "executed",
                "signal": None,
                "linked_alert_ids": [103],
                "executed_at": "2026-01-14T16:00:00Z",
            },
            {
                "id": 303,
                "name": "Sample idea nobody watches",
                "rule": "SMPLD reports a profit",
                "action": "Open a starter",
                "tier": None,
                "status": "active",
                "signal": "unwatched",
                "linked_alert_ids": [],
                "executed_at": None,
            },
        ],
        "recent_handoffs": [
            {
                "received_at": "2026-01-13T18:00:00Z",
                "source": "sample_advisor",
                "summary": "Sample block: one alert, one note",
                "applied_count": 2,
                "skipped_count": 1,
                "flagged_count": 0,
            },
        ],
        "lessons": [
            {
                "symbol": "SMPLB",
                "thesis_outcome": "partial",
                "lesson": "Made-up lesson: sized too big before earnings.",
                "tags": ["sizing", "earnings"],
                "recorded_at": "2026-01-10T12:00:00Z",
            },
            {
                "symbol": "SMPLA",
                "thesis_outcome": "unclear",
                "lesson": "Made-up lesson without tags.",
                "tags": [],
                "recorded_at": "2026-01-05T12:00:00Z",
            },
        ],
        "unsupported_features": ["percent_from_high_on_ratios", "options_data"],
    }


def sample_pack_json() -> str:
    """The sample pack exactly as it is checked in."""
    pack = ContextPack.model_validate(synthetic_pack_data())
    return json.dumps(pack.model_dump(mode="json"), indent=2) + "\n"


class TestMarkdownPinnedTo17:
    def test_only_the_heading_differs_from_the_stored_1_7_rendering(self):
        rendered = render_markdown(ContextPack.model_validate(synthetic_pack_data()))
        stored = STORED_1_7_RENDERING.read_text(encoding="utf-8")

        rendered_head, rendered_body = rendered.split("\n", 1)
        stored_head, stored_body = stored.split("\n", 1)

        # The heading carries the version stamps, so it is the one line that moves.
        assert stored_head == "# IC Context Pack (v1.7, actions v1.6)"
        assert rendered_head == (
            f"# IC Context Pack (v{SCHEMA_VERSION}, actions v{ADVISOR_ACTIONS_VERSION})"
        )
        # Everything below it is byte for byte the 1.7 output for the same data.
        assert rendered_body == stored_body

    def test_new_fields_stay_out_of_the_markdown(self):
        rendered = render_markdown(ContextPack.model_validate(synthetic_pack_data()))
        # The thesis-only item lives in watchlist_theses, which is not rendered.
        assert "Made-up thesis with no target or zones yet." not in rendered
        assert "2026-01-14T21:00" not in rendered  # latest_close_at


class TestSamplePack:
    def test_sample_is_current_with_the_schema(self):
        assert SAMPLE_PACK.read_text(encoding="utf-8") == sample_pack_json(), (
            "docs/api/fixtures/context-pack-1.8.sample.json is stale; regenerate it "
            "(see this module's docstring)"
        )

    def test_sample_validates_and_round_trips_without_loss(self):
        raw = json.loads(SAMPLE_PACK.read_text(encoding="utf-8"))
        pack = ContextPack.model_validate(raw)
        # Round-trip equality catches an unknown key the model would silently drop.
        assert pack.model_dump(mode="json") == raw
        assert raw["schema_version"] == SCHEMA_VERSION == "1.8"

    def test_sample_carries_every_1_8_field(self):
        raw = json.loads(SAMPLE_PACK.read_text(encoding="utf-8"))
        for section, keys in (
            ("active_alerts", {"id"}),
            ("recent_triggers", {"alert_id"}),
            ("triggers", {"id", "linked_alert_ids"}),
            ("watchlist_targets", {"id", "latest_close_at"}),
            ("watchlist_theses", {"id", "symbol", "watchlist", "thesis"}),
        ):
            assert raw[section], section
            for row in raw[section]:
                assert keys <= row.keys(), (section, row)


if __name__ == "__main__":
    if sys.argv[1:] != ["--write-sample"]:
        sys.exit(
            "usage: python -m tests.test_services.test_context_pack_render_pin --write-sample"
        )
    SAMPLE_PACK.parent.mkdir(parents=True, exist_ok=True)
    SAMPLE_PACK.write_text(sample_pack_json(), encoding="utf-8")
    print(f"wrote {SAMPLE_PACK}")
