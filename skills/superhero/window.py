"""Compute the superhero window for a run.

Two cutoffs matter:

* ``fresh_start`` — 17:00 (``CUTOFF_HOUR``) on the most recent working day
  before today. This is the classic "previous off-call" boundary, and it is
  the line between *fresh* inputs (since the last off-call) and *old* ones.
* ``weekend_start`` — 17:00 on the most recent Friday on-or-before
  ``fresh_start``'s day. The shift gathers everything from here, so a run later
  in the week still reaches back to Friday clock-off instead of only to
  yesterday evening.

On a Monday run the two coincide (``fresh_start`` already is Friday 17:00), so
nothing is classed as old.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config


def _offcall_start(now: datetime) -> datetime:
    """17:00 on the most recent working day before today (the fresh boundary).

    Built as a wall-clock time in the zone, so it stays 17:00 across DST.
    """
    tz = now.tzinfo
    start_day = now.date() - timedelta(days=1)
    while start_day.weekday() >= 5:  # Saturday=5, Sunday=6 are not start days
        start_day -= timedelta(days=1)
    return datetime(
        start_day.year, start_day.month, start_day.day, config.CUTOFF_HOUR, 0, tzinfo=tz
    )


def compute_window(now: datetime) -> tuple[datetime, datetime, datetime]:
    """Return (weekend_start, fresh_start, end) in London time.

    ``end`` is ``now`` normalized to the zone. ``fresh_start`` is the previous
    off-call cutoff. ``weekend_start`` is 17:00 on the most recent Friday
    on-or-before ``fresh_start``'s day — the start of the gather window.
    """
    tz = ZoneInfo(config.TZ)
    now = now.replace(tzinfo=tz) if now.tzinfo is None else now.astimezone(tz)

    fresh_start = _offcall_start(now)

    weekend_day = fresh_start.date()
    while weekend_day.weekday() != 4:  # Friday=4
        weekend_day -= timedelta(days=1)
    weekend_start = datetime(
        weekend_day.year, weekend_day.month, weekend_day.day, config.CUTOFF_HOUR, 0, tzinfo=tz
    )

    return weekend_start, fresh_start, now


def local_now() -> datetime:
    """Now in the team's timezone. A bare datetime.now() is the laptop's wall
    clock, which is wrong for the window and the week whenever the two differ."""
    return datetime.now(ZoneInfo(config.TZ))


if __name__ == "__main__":
    weekend_start, fresh_start, end = compute_window(local_now())
    print(f"{weekend_start.isoformat()} {fresh_start.isoformat()} {end.isoformat()}")
