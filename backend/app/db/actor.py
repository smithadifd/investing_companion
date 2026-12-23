"""Tell the database who is writing, for the record of setting changes.

The name goes into the transaction-local setting ``app.actor``. It ends with
the transaction, so it cannot stay on a pooled connection. The database accepts
two forms, ``web`` and ``token:<name>``, and records everything else, silence
included, as ``unknown``.
"""

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, SessionTransaction

ACTOR_WEB = "web"

_INFO_KEY = "setting_change_actor"
_SET_ACTOR = text("SELECT set_config('app.actor', :actor, true)")


def token_actor(name: str) -> str:
    """The writer behind an API token."""
    return f"token:{name}"


async def set_actor(db: AsyncSession, actor: str) -> None:
    """Name the writer for the running transaction and every later one of ``db``."""
    db.info[_INFO_KEY] = actor
    await db.execute(_SET_ACTOR, {"actor": actor})


@event.listens_for(Session, "after_begin")
def _name_the_writer(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    """A request commits more than once, and each commit ends the setting."""
    actor = session.info.get(_INFO_KEY)
    if actor is not None:
        connection.execute(_SET_ACTOR, {"actor": actor})
