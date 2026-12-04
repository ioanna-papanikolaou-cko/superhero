from datetime import datetime
from zoneinfo import ZoneInfo

from resume import (
    LEFTOVERS_HEADING,
    RECAP_TITLE_PREFIX,
    leftovers_block,
    parse_leftovers,
    recap_period,
    recap_title,
)

LONDON = ZoneInfo("Europe/London")


def london(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=LONDON)


def test_recap_week_is_monday_0900_to_next_monday_0900():
    now = london(2026, 11, 4, 14, 0)  # Wednesday
    start, end = recap_period(now)
    assert start == london(2026, 11, 2, 9, 0)   # this week's Monday 09:00
    assert end == london(2026, 11, 9, 9, 0)     # next Monday 09:00


def test_recap_week_before_monday_9am_uses_previous_week():
    now = london(2026, 11, 2, 8, 0)  # Monday, before 09:00
    start, end = recap_period(now)
    assert start == london(2026, 10, 26, 9, 0)
    assert end == london(2026, 11, 2, 9, 0)


def test_recap_week_anchor_is_wall_clock_across_dst():
    now = london(2026, 10, 28, 12, 0)  # Wed after BST->GMT (25 Oct 2026)
    start, _ = recap_period(now)
    assert start == london(2026, 10, 26, 9, 0) and start.hour == 9


def test_leftovers_roundtrip():
    items = [
        {"kind": "pr", "text": "Bump Polly", "url": "https://gh/pr/1"},
        {"kind": "note", "text": "waiting on team X", "url": ""},
    ]
    assert parse_leftovers(leftovers_block(items)) == items


def test_parse_preserves_separator_in_text():
    items = [{"kind": "question", "text": "a · b · c?", "url": "https://s/q"}]
    assert parse_leftovers(leftovers_block(items)) == items


def test_leftovers_block_is_human_readable_slack():
    block = leftovers_block([{"kind": "pr", "text": "openapi#5 — Bump Polly", "url": "https://gh/5"}])
    assert LEFTOVERS_HEADING in block
    assert "<https://gh/5|openapi#5 — Bump Polly>" in block  # a Slack link, not a raw url dump
    assert "<!--" not in block  # no HTML-comment junk


def test_parse_skips_non_bullet_noise_and_prose():
    text = ("💥 comic prose\n\n" + LEFTOVERS_HEADING + "\n"
            "• 🤖 <u|t>\ngarbage line\n• \n_stay super_")
    assert parse_leftovers(text) == [{"kind": "pr", "text": "t", "url": "u"}]


def test_parse_returns_empty_when_no_heading():
    assert parse_leftovers("just a normal message") == []


def test_recap_title_has_prefix_and_date():
    title = recap_title(london(2026, 11, 4, 15, 0))  # a Wednesday
    assert title == RECAP_TITLE_PREFIX + "2 Nov 2026"  # the Monday the week started


def test_leftover_labels_are_short_and_clean():
    from resume import short_label
    raw = ("*:large_blue_circle: BigQuery - Monitors 99th percentile (p99) ingestion delay in the past hour "
           "across all Flink source tables; fires when p99 > 5 min and event_count >= 20*")
    label = short_label(raw)
    assert len(label) <= 90 and label.endswith("…") and "*" not in label and ":large_" not in label
    assert ">" not in label  # would end the Slack link early


def test_leftovers_list_questions_before_alerts_and_notes():
    block = leftovers_block([{"kind": "note", "text": "n"}, {"kind": "alert", "text": "a", "url": "u1"},
                             {"kind": "question", "text": "q", "url": "u2"}])
    assert block.index("❓") < block.index("🚨") < block.index("📝")


def test_config_exposes_github_login():
    import config
    # the recap's "what I did" reconstruction reads this; RESUME.md/README reference it
    assert isinstance(config.GITHUB_LOGIN, str) and config.GITHUB_LOGIN


def test_recap_pastes_into_slack_as_rich_text():
    from resume import to_html
    h = to_html("🦸 *Recap — week of 30 Nov*\n_flair_\n• ❓ <https://s/q1|Ashwin: swap?>")
    assert "<b>Recap — week of 30 Nov</b>" in h and "<i>flair</i>" in h
    assert '<a href="https://s/q1">Ashwin: swap?</a>' in h and "<br>" in h
    assert "&lt;https" not in h  # no raw mrkdwn left


def test_grouped_alerts_keep_every_link_both_ways():
    from resume import leftovers_block, parse_leftovers
    block = leftovers_block([{"kind": "alert", "text": "Visa Bifrost: 2 untouched",
                              "url": "https://s/a1",
                              "links": [{"url": "https://s/a1", "label": "declines"},
                                        {"url": "https://s/a2", "label": "echo failures"}]}])
    assert "Visa Bifrost: 2 untouched: <https://s/a1|declines>, <https://s/a2|echo failures>" in block
    (item,) = parse_leftovers(block)
    assert item["text"] == "Visa Bifrost: 2 untouched"
    assert [lk["url"] for lk in item["links"]] == ["https://s/a1", "https://s/a2"]
