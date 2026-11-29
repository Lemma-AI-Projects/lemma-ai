import random
import uuid
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models.profile import Profile
from services.product_params import USER

# A small palette so each new user gets a distinct, stable avatar color.
AVATAR_PALETTE = (
    "#FF8F50",
    "#A855F7",
    "#0EA5E9",
    "#22C55E",
    "#F43F5E",
    "#EAB308",
    "#6366F1",
    "#14B8A6",
)


async def get_or_create_profile(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    email: str | None,
) -> Profile:
    """Return the caller's profile, creating it on first login.

    Supabase Auth owns identity, so the profile is provisioned lazily the first
    time an authenticated user reaches the backend. Email is treated as
    Supabase-owned and refreshed from the verified token on every call.
    """
    profile = await db.get(Profile, user_id)
    if profile is not None:
        if email and profile.email != email:
            profile.email = email
            await db.commit()
            await db.refresh(profile)
        return profile

    profile = Profile(
        id=user_id,
        email=email or "",
        nickname=None,
        subscription_plan="free",
        avatar_color=random.choice(AVATAR_PALETTE),
    )
    db.add(profile)
    try:
        await db.commit()
    except IntegrityError:
        # A concurrent first request already created it; fall back to that row.
        await db.rollback()
        existing = await db.get(Profile, user_id)
        if existing is None:
            raise
        return existing

    await db.refresh(profile)
    return profile


def _zone(name: str | None) -> ZoneInfo:
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo(USER.default_timezone)


def today_in(timezone_name: str | None, *, now: datetime) -> date:
    """The calendar day `now` falls on in the given IANA timezone (days change
    at local midnight). A missing or unknown name uses the default."""
    return now.astimezone(_zone(timezone_name)).date()


def check_default_timezone() -> None:
    """Startup gate: refuse to run when the default timezone can't be loaded
    (e.g. no tz database on the host) — every "today" depends on it."""
    try:
        ZoneInfo(USER.default_timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise RuntimeError(f"default timezone {USER.default_timezone!r} cannot be loaded") from exc


async def local_today(db: AsyncSession, *, user_id: uuid.UUID) -> date:
    """The user's "today", computed now (in a Celery task: when it runs,
    never when it was enqueued)."""
    timezone_name = (
        await db.execute(select(Profile.timezone).where(Profile.id == user_id))
    ).scalar_one_or_none()
    return today_in(timezone_name, now=datetime.now(UTC))
