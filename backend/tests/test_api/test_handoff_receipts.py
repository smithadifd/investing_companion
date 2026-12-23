"""Tests for handoff execution receipts."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.handoff import HandoffActionResult, HandoffReceiptCreate
from app.services.context_pack import ContextPackService
from app.services.handoff import HandoffService
from tests.factories import create_test_user


def _receipt(summary: str = "Test handoff block") -> HandoffReceiptCreate:
    return HandoffReceiptCreate(
        summary=summary,
        actions=[
            HandoffActionResult(
                action="ADD_ALERT", target="KTOS", result="applied", detail="id 1"
            ),
            HandoffActionResult(
                action="ADD_TO_WATCHLIST",
                target="RCAT",
                result="skipped",
                detail="amendment",
            ),
            HandoffActionResult(
                action="ADD_RATIO",
                target="USD/JPY",
                result="flagged",
                detail="unsupported",
            ),
        ],
    )


class TestHandoffService:
    async def test_record_counts_results(self, db: AsyncSession, test_user):
        service = HandoffService(db)

        receipt = await service.record(_receipt(), user_id=test_user.id)

        assert receipt.applied_count == 1
        assert receipt.skipped_count == 1
        assert receipt.flagged_count == 1
        assert receipt.actions[0].target == "KTOS"

    async def test_receipts_appear_in_context_pack(self, db: AsyncSession, test_user):
        await HandoffService(db).record(_receipt(), user_id=test_user.id)

        pack = await ContextPackService(db).build(test_user.id)

        from app.schemas.context_pack import SCHEMA_VERSION

        assert pack.schema_version == SCHEMA_VERSION
        assert len(pack.recent_handoffs) == 1
        assert pack.recent_handoffs[0].summary == "Test handoff block"
        assert pack.recent_handoffs[0].applied_count == 1

    async def test_each_pack_shows_only_its_own_users_receipts(
        self, db: AsyncSession, test_user
    ):
        other = await create_test_user(db, email="other@example.com")
        service = HandoffService(db)
        await service.record(_receipt("mine"), user_id=test_user.id)
        await service.record(_receipt("theirs"), user_id=other.id)

        mine = await ContextPackService(db).build(test_user.id)
        theirs = await ContextPackService(db).build(other.id)

        assert [h.summary for h in mine.recent_handoffs] == ["mine"]
        assert [h.summary for h in theirs.recent_handoffs] == ["theirs"]

    async def test_receipt_with_no_user_appears_in_no_pack(
        self, db: AsyncSession, test_user
    ):
        # A receipt is never shared, so a legacy row with no user is shown to
        # nobody (unlike a shared watchlist with a null owner).
        other = await create_test_user(db, email="other@example.com")
        await HandoffService(db).record(_receipt("orphan"), user_id=None)

        mine = await ContextPackService(db).build(test_user.id)
        theirs = await ContextPackService(db).build(other.id)

        assert mine.recent_handoffs == []
        assert theirs.recent_handoffs == []


class TestHandoffEndpoint:
    async def test_requires_auth(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/export/handoff-receipts", json=_receipt().model_dump()
        )
        assert response.status_code == 401

    async def test_creates_receipt(self, authed_client: AsyncClient):
        response = await authed_client.post(
            "/api/v1/export/handoff-receipts", json=_receipt().model_dump()
        )

        assert response.status_code == 201
        body = response.json()
        assert body["applied_count"] == 1
        assert body["source"] == "investing_hub"

    async def test_posted_receipt_lands_in_the_posters_pack_only(
        self, authed_client: AsyncClient, db: AsyncSession, test_user
    ):
        other = await create_test_user(db, email="other@example.com")
        response = await authed_client.post(
            "/api/v1/export/handoff-receipts", json=_receipt("posted").model_dump()
        )
        assert response.status_code == 201

        mine = await ContextPackService(db).build(test_user.id)
        theirs = await ContextPackService(db).build(other.id)

        assert [h.summary for h in mine.recent_handoffs] == ["posted"]
        assert theirs.recent_handoffs == []

    async def test_rejects_bad_result_value(self, authed_client: AsyncClient):
        payload = _receipt().model_dump()
        payload["actions"][0]["result"] = "exploded"

        response = await authed_client.post(
            "/api/v1/export/handoff-receipts", json=payload
        )
        assert response.status_code == 422
