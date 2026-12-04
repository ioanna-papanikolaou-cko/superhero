from datetime import date, datetime
from zoneinfo import ZoneInfo

from window import compute_window

LONDON = ZoneInfo("Europe/London")


def london(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=LONDON)


def test_monday_window_is_friday_1700_with_nothing_old():
    now = london(2026, 11, 2, 9, 0)  # Monday
    weekend_start, fresh_start, end = compute_window(now)
    # weekend start and fresh cutoff coincide → no "old" bucket on a Monday
    assert (weekend_start.weekday(), weekend_start.hour) == (4, 17)  # Friday 17:00
    assert weekend_start.date() == date(2026, 10, 30)
    assert fresh_start == weekend_start
    assert end == now


def test_weekday_reaches_back_to_friday_with_fresh_at_previous_day():
    now = london(2026, 11, 4, 9, 0)  # Wednesday
    weekend_start, fresh_start, _ = compute_window(now)
    assert weekend_start == london(2026, 10, 30, 17, 0)  # last Friday clock-off
    assert fresh_start == london(2026, 11, 3, 17, 0)      # previous off-call (Tue)


def test_friday_reaches_back_to_previous_friday():
    now = london(2026, 11, 6, 9, 0)  # Friday
    weekend_start, fresh_start, _ = compute_window(now)
    assert weekend_start == london(2026, 10, 30, 17, 0)  # previous Friday
    assert fresh_start == london(2026, 11, 5, 17, 0)      # Thursday off-call


def test_run_before_cutoff_still_uses_previous_1700():
    now = london(2026, 11, 4, 8, 0)  # before 17:00
    weekend_start, fresh_start, _ = compute_window(now)
    assert weekend_start == london(2026, 10, 30, 17, 0)
    assert fresh_start == london(2026, 11, 3, 17, 0)


def test_dst_boundary_start_is_wall_clock_1700():
    # BST->GMT change was 25 Oct 2026; this Monday is 26 Oct
    now = london(2026, 10, 26, 9, 0)
    weekend_start, fresh_start, _ = compute_window(now)
    assert weekend_start.hour == 17 and weekend_start.date() == date(2026, 10, 23)  # Friday 17:00
    assert fresh_start == weekend_start


def test_naive_now_is_treated_as_london():
    now = datetime(2026, 11, 4, 9, 0)  # naive
    weekend_start, fresh_start, end = compute_window(now)
    assert weekend_start == london(2026, 10, 30, 17, 0)
    assert fresh_start == london(2026, 11, 3, 17, 0)
    assert end.tzinfo is not None
