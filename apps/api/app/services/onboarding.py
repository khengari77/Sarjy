"""First-run onboarding state on ``user_settings``: read, tick a step, skip. Every write is idempotent."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.onboarding import complete, ticked
from app.infrastructure.database import UserSetting
from app.infrastructure.upsert import insert_ignore


@dataclass(frozen=True)
class Onboarding:
    steps: list[str]
    done: bool
    skipped: bool
    intro_seen: bool

    @property
    def show(self) -> bool:
        """The card shows after the full introduction, until every step is ticked or the user skips it."""
        return self.intro_seen and not self.done and not self.skipped


def _state(row: UserSetting | None) -> Onboarding:
    if row is None:
        return Onboarding(steps=[], done=False, skipped=False, intro_seen=False)
    return Onboarding(
        steps=ticked(row.onboarding_steps, ""),
        done=row.onboarding_done_at is not None,
        skipped=row.onboarding_skipped_at is not None,
        intro_seen=row.intro_seen_at is not None,
    )


async def _row(db: AsyncSession, owner_id: str) -> UserSetting:
    await insert_ignore(db, UserSetting, {"owner_id": owner_id}, index_elements=["owner_id"])
    row = await db.get(UserSetting, owner_id, with_for_update=True, populate_existing=True)
    if row is None:  # inserted just above in this transaction
        raise RuntimeError("user_settings row vanished")
    return row


async def read(db: AsyncSession, owner_id: str) -> Onboarding:
    return _state(await db.get(UserSetting, owner_id))


async def tick(db: AsyncSession, owner_id: str, step: str) -> Onboarding:
    """Add one step; the last one also records completion. Repeats and late ticks change nothing."""
    row = await _row(db, owner_id)
    steps = ticked(row.onboarding_steps, step)
    if steps != (row.onboarding_steps or []):
        row.onboarding_steps = steps
    if complete(steps) and row.onboarding_done_at is None:
        row.onboarding_done_at = datetime.now(UTC).isoformat()
    await db.commit()
    return _state(row)


async def skip(db: AsyncSession, owner_id: str) -> Onboarding:
    row = await _row(db, owner_id)
    if row.onboarding_skipped_at is None:
        row.onboarding_skipped_at = datetime.now(UTC).isoformat()
    await db.commit()
    return _state(row)


__all__ = ["Onboarding", "read", "skip", "tick"]
