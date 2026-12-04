import json
from datetime import date

import metrics

DD = "Datadog <botuser-T0-A1@slack-bots.com> (U01)"
MC = "Monte Carlo <botuser-T0-A2@slack-bots.com> (U02)"
HUMAN = "Ada Lovelace <ada@checkout.com> (U03)"
MONTHS = metrics.month_ranges("2026-06", "2026-07")


def _msg(sender, ts, *lines):
    return "\n".join([f"=== Message from {sender} at 2026-06-01 10:00:00 CEST === ",
                      f"Message TS: {ts}", *lines])


def _page(channel, *msgs, cursor=None):
    info = (f"There are more messages available. To view the next page, use cursor: `{cursor}`"
            if cursor else "There are no more messages available.")
    return {"messages": f"Channel: #{channel} (C1)\n\n" + "\n\n".join(msgs), "pagination_info": info}


def _run(pages, tz="UTC"):
    by_channel, unfinished = metrics.collect(pages)
    return metrics.slack_metrics(by_channel, MONTHS, ["alerts"], ["ask"], tz, 17), unfinished


def test_month_ranges_cross_a_year_boundary():
    got = metrics.month_ranges("2026-11", "2027-01")
    assert [m[0] for m in got] == ["2026-11", "2026-12", "2027-01"]
    assert got[1][1:] == (date(2026, 12, 1), date(2027, 1, 1))


def test_last_full_months_excludes_the_current_month():
    assert metrics.last_full_months(6, date(2026, 12, 3)) == ("2026-06", "2026-11")
    assert metrics.last_full_months(2, date(2026, 1, 15)) == ("2025-11", "2025-12")


def test_alert_counts_split_by_source_and_month():
    # 1780308000 = Mon 2026-06-01 10:00 UTC; 1782900000 = Wed 2026-07-01 10:00 UTC
    pages = [_page("alerts",
                   _msg(DD, "1780308000.000100", "> Attachment: Triggered: High errors: Svc (https://x)"),
                   _msg(MC, "1780308060.000100", "> Status updated to *Acknowledged* by Ada"),
                   _msg(DD, "1782900000.000100", "> Attachment: Warn: Slow: Svc (https://x)"))]
    got, _ = _run(pages)
    june, july = got["2026-06"]["alerts"], got["2026-07"]["alerts"]
    assert june["total"] == 2 and july["total"] == 1
    assert june["by_source"] == {"Datadog": 1, "Monte Carlo": 1}
    assert (june["triggered"], june["acknowledged"], july["warnings"]) == (1, 1, 1)
    assert june["top_monitors"][0] == {"title": "High errors: Svc", "alerts": 1}


def test_lone_eyes_reaction_is_not_a_human_signal():
    pages = [_page("alerts",
                   _msg(DD, "1780308000.000100", "> Reactions: eyes (1)"),
                   _msg(DD, "1780308060.000100", "> Reactions: eyes (1), point_up (1)"))]
    a = _run(pages)[0]["2026-06"]["alerts"]
    assert a["human_reaction_pct"] == 50 and a["no_human_signal_pct"] == 50


def test_out_of_hours_uses_the_profile_timezone():
    # 1780300800 = Mon 2026-06-01 08:00 UTC: in hours in UTC, still 04:00 in New York.
    pages = [_page("alerts", _msg(DD, "1780300800.000100"))]
    assert _run(pages, "UTC")[0]["2026-06"]["alerts"]["out_of_hours_pct"] == 0
    assert _run(pages, "America/New_York")[0]["2026-06"]["alerts"]["out_of_hours_pct"] == 100


def test_overlapping_pages_do_not_double_count():
    one = _msg(DD, "1780308000.000100")
    got, _ = _run([_page("alerts", one), _page("alerts", one, _msg(DD, "1780308060.000100"))])
    assert got["2026-06"]["alerts"]["total"] == 2


def test_human_posts_in_alert_channels_and_bots_in_question_channels_are_ignored():
    pages = [_page("alerts", _msg(HUMAN, "1780308000.000100")),
             _page("ask", _msg(DD, "1780308000.000200"),
                   _msg(HUMAN, "1780308000.000300", "> Thread: 4 replies (latest: x)"),
                   _msg(HUMAN, "1780308000.000400"))]
    got, _ = _run(pages)
    assert got["2026-06"]["alerts"]["total"] == 0
    assert got["2026-06"]["questions"] == {"posts": 2, "askers": 1, "median_replies": 2.0, "no_replies": 1}


def _cursor(ts):
    import base64
    return base64.b64encode(f"next_ts:{ts.replace('.', '')}".encode()).decode()


def test_cursor_is_reported_until_the_page_it_points_to_is_fetched():
    cur = _cursor("1780308000.000100")
    newer = _page("alerts", _msg(DD, "1780308060.000100"), cursor=cur)
    next_page = _page("alerts", _msg(DD, "1780308000.000100"))
    unrelated_older = _page("alerts", _msg(DD, "1780300000.000100"))
    assert _run([newer])[1] == [{"channel": "alerts", "oldest_ts": 1780308060.0001, "cursor": cur}]
    assert len(_run([newer, unrelated_older])[1]) == 1
    assert _run([newer, next_page])[1] == []


def test_days_without_alerts_are_listed_as_gaps():
    got, _ = _run([_page("alerts", _msg(DD, "1780308000.000100"))])
    gaps = got["2026-06"]["days_without_messages"]["alerts"]
    assert 1 not in gaps and gaps[:2] == [2, 3] and len(gaps) == 29


def test_load_pages_skips_files_that_are_not_pages(tmp_path):
    (tmp_path / "a.txt").write_text(json.dumps(_page("alerts", _msg(DD, "1780308000.000100"))))
    (tmp_path / "b.txt").write_text("not json")
    (tmp_path / "c.txt").write_text(json.dumps({"other": 1}))
    assert len(metrics.load_pages([str(tmp_path)])) == 1


def _pr(repo, login, title, created="2026-06-01T00:00:00Z", closed="2026-06-03T00:00:00Z"):
    return {"repository": {"name": repo}, "author": {"login": login}, "title": title,
            "createdAt": created, "closedAt": closed}


def test_pr_metrics_keeps_team_repos_and_separates_dependabot_from_cerebro():
    calls = []

    def search(args, org):
        calls.append(args)
        return [_pr("ours", "app/dependabot", "Bump cerebro-sdk"),
                _pr("ours", "octocat", "[cerebro] mutation tests", closed="2026-06-05T00:00:00Z"),
                _pr("theirs", "app/dependabot", "Bump x")]

    got = metrics.pr_metrics(MONTHS[:1], {"ours"}, "org", search=search)["2026-06"]
    assert got["dependabot"] == {"opened": 1, "merged": 1, "median_days_to_merge": 2.0, "repos": 1}
    assert got["cerebro"] == {"opened": 1, "merged": 1, "median_days_to_merge": 4.0, "repos": 1}
    assert ["--created", "2026-06-01..2026-06-30"] == calls[0][-2:]


def test_markdown_report_has_a_table_per_section():
    got, unfinished = _run([_page("alerts", _msg(DD, "1780308000.000100"), cursor="abc")])
    md = metrics.to_markdown({"slack": got, "unfinished_pages": unfinished})
    assert "## Alerts" in md and "## Questions" in md and "cursor `abc`" in md
    assert "| 2026-06 | 1 |" in md


# ---------- coverage: only report what was genuinely not read ----------

def _resume_at(ts):
    import base64
    return base64.b64encode(f"next_ts:{int(ts * 1_000_000)}".encode()).decode()


def test_quiet_day_inside_a_read_page_is_not_a_gap():
    # one page holds alerts on 1 Jun and 3 Jun: 2 Jun was read and was simply quiet
    pages = [_page("alerts", _msg(DD, "1780308000.000100"), _msg(DD, "1780480800.000100"))]
    by_channel, _ = metrics.collect(pages)
    blind = metrics.slack_metrics(by_channel, MONTHS, ["alerts"], [], "UTC", 17)
    assert 2 in blind["2026-06"]["days_without_messages"]["alerts"]
    seen = metrics.slack_metrics(by_channel, MONTHS, ["alerts"], [], "UTC", 17,
                                 read=metrics.coverage(pages))
    missing = seen["2026-06"]["days_without_messages"]["alerts"]
    assert 2 not in missing  # read, quiet
    assert 4 in missing      # after the page's newest message: never read


def test_followed_cursor_joins_pages_into_one_read_stretch():
    newer = _page("alerts", _msg(DD, "1780653600.000100"), cursor=_resume_at(1780480800.0001))  # 5 Jun
    older = _page("alerts", _msg(DD, "1780480800.000100"), _msg(DD, "1780308000.000100"))    # 3 + 1 Jun
    stretches = metrics.coverage([newer, older])["alerts"]
    assert len(stretches) == 1
    assert stretches[0] == (1780308000.0001, 1780653600.0001)


def test_unfollowed_cursor_outside_the_report_range_is_ignored():
    inside = {"channel": "alerts", "oldest_ts": 1781000000.0, "cursor": _resume_at(1781000000.0)}  # Jun 2026
    older = {"channel": "alerts", "oldest_ts": 1764322477.0, "cursor": _resume_at(1764322477.0)}   # Nov 2025
    assert metrics.unfinished_in_range([inside, older], MONTHS, "UTC") == [inside]


def test_a_capped_search_month_is_flagged_and_not_cached(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERHERO_CACHE_DIR", str(tmp_path))
    hit = {"repository": {"name": "r"}, "author": {"login": "app/dependabot"}, "title": "Bump",
           "createdAt": "2026-10-02T00:00:00Z", "closedAt": "2026-10-03T00:00:00Z"}
    months = metrics.month_ranges("2026-10", "2026-10")
    out = metrics.pr_metrics_cached(months, {"r"}, "o", search=lambda q, org: [hit] * metrics.SEARCH_CAP,
                                    today=date(2026, 12, 3))
    assert out["2026-10"]["incomplete"] is True and metrics.load_pr_cache() == {}


def test_markdown_marks_a_capped_month_as_partial():
    row = lambda: {"opened": 3, "merged": 2, "median_days_to_merge": 1.5}
    md = metrics.to_markdown({"prs": {
        "2026-10": {"dependabot": row(), "cerebro": row()},
        "2026-11": {"dependabot": row(), "cerebro": row(), "incomplete": True},
    }})
    assert "| 2026-10 |" in md
    assert "| 2026-11 (partial) |" in md
    assert "search cap" in md
