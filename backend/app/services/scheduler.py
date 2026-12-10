"""APScheduler: runs guest cleanup every GUEST_CLEANUP_INTERVAL_MINUTES (advisory-locked)."""

from apscheduler.schedulers.asyncio import AsyncIOScheduler  # type: ignore[import-untyped]

from app.services.guest_cleanup import CleanupTrigger


def build_scheduler(trigger: CleanupTrigger, interval_minutes: int) -> AsyncIOScheduler | None:
    """The scheduler, not started yet. None when the interval is 0 (job turned off)."""
    if interval_minutes <= 0:
        return None
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        trigger.run,
        "interval",
        minutes=interval_minutes,
        id="guest_cleanup",
        max_instances=1,
        coalesce=True,
    )
    return scheduler
