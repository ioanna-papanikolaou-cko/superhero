"""Monthly superhero workload metrics: alerts, questions and bot PRs.

Two sources, one report:

    python3 metrics.py prs   --months 6                  # GitHub, fully scripted (gh)
    python3 metrics.py slack --months 6 <dump-dir>...    # saved Slack channel pages
    python3 metrics.py all   --months 6 <dump-dir>...    # both, one report

`--months N` means the last N full calendar months; `--from 2026-06 --to 2026-11`
picks an explicit range. `--format md` prints markdown tables instead of JSON and
`--out FILE` also writes the JSON.

Slack has no scripted source here (the Slack MCP is only reachable from Claude),
so the `slack` half aggregates pages Claude fetched with `slack_read_channel` in
`response_format: detailed`. Each page is the JSON the tool returns
(`{"messages": "...", "pagination_info": "..."}`); pages over the inline size cap
are saved to disk by the harness and can be passed as a directory. The report
lists days with no messages and pages that still have a continuation cursor, so
gaps are visible instead of silently undercounted.
"""

import argparse
import base64
import bisect
import collections
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config
import prs

WORKDAY_START_HOUR = 8
# Alert Wingman auto-reacts with this on nearly every alert, so it is not a human signal.
BOT_REACTION = "eyes"

_MSG_SPLIT = re.compile(r"\n(?==== Message from )")
_HEADER = re.compile(r"=== Message from (.*?) at ")
_TS = re.compile(r"Message TS: (\d+\.\d+)")
_CHANNEL = re.compile(r"Channel: #(\S+) \((\w+)\)")
_THREAD = re.compile(r"Thread: (\d+) repl")
_REACTIONS = re.compile(r"Reactions: (.*)")
_REACTION = re.compile(r"([\w+\-']+) \(\d+\)")
_CURSOR = re.compile(r"cursor: `([^`]+)`")
_TITLE = re.compile(r"Attachment: (?:(Triggered|Re-Triggered|Warn|Recovered|No data): )?(.*?) \(https")


# ---------- months ----------

def month_ranges(first: str, last: str) -> list[tuple[str, date, date]]:
    """[(label 'YYYY-MM', first day, first day of next month)] for first..last inclusive."""
    y, m = (int(x) for x in first.split("-"))
    ly, lm = (int(x) for x in last.split("-"))
    out = []
    while (y, m) <= (ly, lm):
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        out.append((f"{y:04d}-{m:02d}", date(y, m, 1), date(ny, nm, 1)))
        y, m = ny, nm
    return out


def last_full_months(n: int, today: date) -> tuple[str, str]:
    """(first, last) labels of the n full calendar months before `today`'s month."""
    y, m = today.year, today.month
    labels = []
    for _ in range(n):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        labels.append(f"{y:04d}-{m:02d}")
    return labels[-1], labels[0]


# ---------- Slack pages ----------

def is_bot_sender(sender: str) -> bool:
    """Bots post from *@slack-bots.com or with no email at all (Slackbot, workflow bots)."""
    m = re.search(r"@([A-Za-z0-9.-]+)", sender or "")
    if not m:
        return True
    domain = m.group(1).lower().rstrip(".")
    return domain == "slack-bots.com" or domain.endswith(".slack-bots.com")


def alert_source(sender: str) -> str:
    low = sender.lower()
    for name, key in (("Datadog", "datadog"), ("Monte Carlo", "monte"), ("Spacelift", "spacelift")):
        if key in low:
            return name
    return "Other"


def parse_page(page: dict) -> tuple[str, list[dict], str | None]:
    """(channel name, messages, continuation cursor) from one slack_read_channel result."""
    text = page.get("messages") or ""
    ch = _CHANNEL.search(text)
    if not ch:
        return "", [], None
    msgs = []
    for block in _MSG_SPLIT.split(text):
        header, ts = _HEADER.match(block), _TS.search(block)
        if not header or not ts:
            continue
        thread = _THREAD.search(block)
        reactions = _REACTIONS.search(block)
        title = _TITLE.search(block)
        msgs.append({
            "ts": ts.group(1),
            "sender": header.group(1),
            "replies": int(thread.group(1)) if thread else 0,
            "reactions": _REACTION.findall(reactions.group(1)) if reactions else [],
            "acknowledged": "Acknowledged" in block,
            "severity": title.group(1) if title else None,
            "title": title.group(2) if title else None,
        })
    cursor = _CURSOR.search(page.get("pagination_info") or "")
    return ch.group(1), msgs, cursor.group(1) if cursor else None


def load_pages(paths: list[str]) -> list[dict]:
    """Every parseable page under the given files/directories; other files are skipped."""
    files = []
    for p in paths:
        files += sorted(glob.glob(os.path.join(p, "*"))) if os.path.isdir(p) else [p]
    pages = []
    for f in files:
        try:
            with open(f) as fh:
                page = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(page, dict) and isinstance(page.get("messages"), str):
            pages.append(page)
    return pages


def cursor_ts(cursor: str) -> float | None:
    """Slack MCP cursors are base64 `next_ts:<microseconds>`: where the next page starts."""
    try:
        return int(base64.b64decode(cursor).decode().split("next_ts:")[1]) / 1_000_000
    except (ValueError, IndexError):
        return None


def collect(pages: list[dict]) -> tuple[dict, list[dict]]:
    """({channel: {ts: message}} deduplicated, pages whose continuation was never fetched)."""
    by_channel: dict[str, dict] = collections.defaultdict(dict)
    spans, cursors = [], []
    for i, page in enumerate(pages):
        channel, msgs, cursor = parse_page(page)
        if not msgs:
            continue
        for m in msgs:
            by_channel[channel][m["ts"]] = m
        stamps = [float(m["ts"]) for m in msgs]
        spans.append((i, channel, min(stamps), max(stamps)))
        if cursor:
            cursors.append((i, channel, min(stamps), cursor))
    unfinished = []
    for i, channel, oldest, cursor in cursors:
        # Followed up if another page of the channel covers the point the cursor resumes from.
        resume = cursor_ts(cursor) or oldest
        covered = any(j != i and ch == channel and lo <= resume <= hi + 0.000001
                      for j, ch, lo, hi in spans)
        if not covered:
            unfinished.append({"channel": channel, "oldest_ts": oldest, "cursor": cursor})
    return by_channel, unfinished


def coverage(pages: list[dict]) -> dict[str, list[tuple[float, float]]]:
    """{channel: merged (oldest, newest) stretches of history that were read}.

    A page is a contiguous slice of a channel, so everything between its oldest
    and newest message was read; a page whose cursor was followed joins up with
    its continuation. A day with no messages inside such a stretch was genuinely
    quiet. A day outside every stretch was never read."""
    spans = collections.defaultdict(list)
    for page in pages:
        channel, msgs, cursor = parse_page(page)
        if not msgs:
            continue
        stamps = [float(m["ts"]) for m in msgs]
        lo, hi = min(stamps), max(stamps)
        # the cursor says where the next page starts, so the read reaches that far
        resume = cursor_ts(cursor) if cursor else None
        spans[channel].append((min(lo, resume) if resume else lo, hi))
    merged = {}
    for channel, items in spans.items():
        out = []
        for lo, hi in sorted(items):
            if out and lo <= out[-1][1] + 1:
                out[-1] = (out[-1][0], max(out[-1][1], hi))
            else:
                out.append((lo, hi))
        merged[channel] = out
    return merged


def _was_read(stretches: list[tuple[float, float]], start: float, end: float) -> bool:
    return any(lo <= start and end <= hi for lo, hi in stretches)


def unfinished_in_range(unfinished: list[dict], months, tz: str) -> list[dict]:
    """Only the unfollowed pages that matter for this report: a cursor that
    resumes before the first month just points at older history nobody asked for."""
    zone = ZoneInfo(tz)
    first, last = months[0][1], months[-1][2]
    start = datetime(first.year, first.month, first.day, tzinfo=zone).timestamp()
    end = datetime(last.year, last.month, last.day, tzinfo=zone).timestamp()
    keep = []
    for u in unfinished:
        resume = cursor_ts(u["cursor"]) or u["oldest_ts"]
        if start < resume <= end and u["oldest_ts"] > start:
            keep.append(u)
    return keep


def _out_of_hours(when: datetime, cutoff_hour: int) -> bool:
    return when.weekday() >= 5 or not WORKDAY_START_HOUR <= when.hour < cutoff_hour


def slack_metrics(by_channel: dict, months, alert_channels, question_channels,
                  tz: str, cutoff_hour: int, read: dict | None = None) -> dict:
    """Per-month numbers. `read` (from coverage()) lets the gap check tell a quiet
    day that was read from a day that was never fetched; without it every
    message-less day in an alert channel is reported."""
    zone = ZoneInfo(tz)
    starts = [datetime(d.year, d.month, d.day, tzinfo=zone).timestamp() for _, d, _ in months]
    end = datetime(months[-1][2].year, months[-1][2].month, months[-1][2].day, tzinfo=zone).timestamp()
    labels = [label for label, _, _ in months]

    alerts = {l: collections.Counter() for l in labels}
    sources = {l: collections.Counter() for l in labels}
    titles = {l: collections.Counter() for l in labels}
    days = {l: collections.Counter() for l in labels}
    questions = {l: {"replies": [], "askers": set(), "unanswered": 0} for l in labels}
    seen_days = collections.defaultdict(set)

    for channel, msgs in by_channel.items():
        is_alert, is_question = channel in alert_channels, channel in question_channels
        if not (is_alert or is_question):
            continue
        for m in msgs.values():
            t = float(m["ts"])
            if not starts[0] <= t < end:
                continue
            label = labels[bisect.bisect_right(starts, t) - 1]
            when = datetime.fromtimestamp(t, zone)
            seen_days[(channel, label)].add(when.day)
            bot = is_bot_sender(m["sender"])
            if is_alert and bot:
                a = alerts[label]
                a["alerts"] += 1
                sources[label][alert_source(m["sender"])] += 1
                days[label][when.strftime("%Y-%m-%d")] += 1
                a["out_of_hours"] += _out_of_hours(when, cutoff_hour)
                a["with_thread"] += m["replies"] > 0
                human = any(r != BOT_REACTION for r in m["reactions"])
                a["human_reaction"] += human
                a["acknowledged"] += m["acknowledged"]
                a["no_human_signal"] += not (human or m["acknowledged"])
                if m["severity"] in ("Triggered", "Re-Triggered"):
                    a["triggered"] += 1
                elif m["severity"] == "Warn":
                    a["warnings"] += 1
                if m["title"]:
                    titles[label][m["title"]] += 1
            elif is_question and not bot:
                q = questions[label]
                q["replies"].append(m["replies"])
                q["askers"].add(m["sender"])
                q["unanswered"] += m["replies"] == 0

    result = {}
    for (label, first, nxt) in months:
        a, n = alerts[label], alerts[label]["alerts"]
        busiest = days[label].most_common(1)
        q = questions[label]
        pct = lambda k: round(100 * a[k] / n) if n else None
        gaps = {}
        month_days = set(range(1, (nxt - first).days + 1))
        for channel in list(alert_channels) + list(question_channels):
            if channel not in by_channel and channel not in alert_channels:
                continue  # a question channel with no dump: quiet is normal there
            missing = sorted(month_days - seen_days[(channel, label)])
            if read is not None:
                day_start = lambda d: datetime(first.year, first.month, d, tzinfo=zone).timestamp()
                missing = [d for d in missing
                           if not _was_read(read.get(channel, []), day_start(d), day_start(d) + 86400)]
            # Quiet weekends are normal in question channels; only alert channels fire daily.
            if missing and channel in alert_channels:
                gaps[channel] = missing
        result[label] = {
            "alerts": {
                "total": n,
                "per_day": round(n / (nxt - first).days, 1),
                "by_source": dict(sources[label]),
                "triggered": a["triggered"],
                "warnings": a["warnings"],
                "out_of_hours_pct": pct("out_of_hours"),
                "human_reaction_pct": pct("human_reaction"),
                "no_human_signal_pct": pct("no_human_signal"),
                "with_thread": a["with_thread"],
                "acknowledged": a["acknowledged"],
                "busiest_day": {"date": busiest[0][0], "alerts": busiest[0][1]} if busiest else None,
                "top_monitors": [{"title": t, "alerts": c} for t, c in titles[label].most_common(3)],
            },
            "questions": {
                "posts": len(q["replies"]),
                "askers": len(q["askers"]),
                "median_replies": statistics.median(q["replies"]) if q["replies"] else None,
                "no_replies": q["unanswered"],
            },
            "days_without_messages": gaps,
        }
    return result


# ---------- GitHub bot PRs ----------

def _gh_search(extra: list[str], org: str, pause: float = 8, retry_wait: float = 60,
               notify=None) -> list[dict]:
    """`gh search prs`, paced: the search API has a low secondary rate limit.
    `notify(stderr)` is called before each retry wait, and with None once a
    search gets through, so a caller can show why the count is slow."""
    err = ""
    for _ in range(6):
        time.sleep(pause)
        out = subprocess.run(
            ["gh", "search", "prs", "--owner", org, "--limit", "1000",
             "--json", "repository,createdAt,closedAt,author,title,url", *extra],
            capture_output=True, text=True)
        if out.returncode == 0:
            if notify:
                notify(None)
            return json.loads(out.stdout)
        err = out.stderr
        if prs.is_auth_error(err):
            break
        if notify:
            notify(err)
        time.sleep(retry_wait)
    raise SystemExit("gh search prs failed: " + err.strip()[:300])


def _days_open(pr: dict) -> float:
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
    return (parse(pr["closedAt"]) - parse(pr["createdAt"])).total_seconds() / 86400


def summarise_prs(opened: list[dict], merged: list[dict]) -> dict:
    spans = [_days_open(p) for p in merged]
    return {
        "opened": len(opened),
        "merged": len(merged),
        "median_days_to_merge": round(statistics.median(spans), 1) if spans else None,
        "repos": len({p["repository"]["name"] for p in merged}),
    }


SEARCH_CAP = 1000  # gh search returns at most this many hits per query


def pr_metrics(months, repos: set[str], org: str, search=_gh_search) -> dict:
    """Bot PRs per month. A search that hits the org-wide cap may have dropped
    some of the team's PRs, so that month is flagged `incomplete` (and never cached)."""
    kinds = {"dependabot": ["--author", "app/dependabot"], "cerebro": ["cerebro", "--match", "title"]}
    result = {}
    for label, first, nxt in months:
        rng = f"{first.isoformat()}..{(nxt - timedelta(days=1)).isoformat()}"
        row, capped = {}, False
        for kind, query in kinds.items():
            keep = lambda found: [
                p for p in found
                if p["repository"]["name"] in repos
                and prs.classify_type((p.get("author") or {}).get("login"), p.get("title")) == kind]
            opened = search(query + ["--created", rng], org)
            merged = search(query + ["--merged", "--merged-at", rng], org)
            capped = capped or len(opened) >= SEARCH_CAP or len(merged) >= SEARCH_CAP
            row[kind] = summarise_prs(keep(opened), keep(merged))
        if capped:
            row["incomplete"] = True
        result[label] = row
        print(label, json.dumps(row), file=sys.stderr, flush=True)
    return result


def pr_cache_path() -> str:
    base = os.environ.get("SUPERHERO_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "superhero")
    return os.path.join(base, f"pr-metrics-{config.PROFILE_NAME}.json")


def load_pr_cache() -> dict:
    try:
        with open(pr_cache_path()) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def store_pr_months(rows: dict) -> None:
    """Remember finished months' bot-PR numbers: a past month's counts no longer
    change, and each one costs ~40 s of rate-limited GitHub searches to redo."""
    cache = load_pr_cache()
    cache.update(rows)
    path = pr_cache_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(cache, fh, indent=1)


def pr_metrics_cached(months, repos: set[str], org: str, search=_gh_search,
                      today: date | None = None, use_cache: bool = True) -> dict:
    """pr_metrics, but months already counted come from the on-disk cache. Only
    months that have ended are cached; the current month is always recounted."""
    this_month = (today or date.today()).strftime("%Y-%m")
    cache = load_pr_cache() if use_cache else {}
    result = {}
    for month in months:
        label = month[0]
        if label in cache:
            result[label] = cache[label]
            continue
        row = pr_metrics([month], repos, org, search)
        result.update(row)
        if use_cache and label < this_month and not row[label].get("incomplete"):
            store_pr_months(row)
    return result


# ---------- report ----------

def _table(header: list[str], rows: list[list]) -> str:
    fmt = lambda cells: "| " + " | ".join("–" if c is None else str(c) for c in cells) + " |"
    return "\n".join([fmt(header), fmt(["---"] * len(header)), *(fmt(r) for r in rows)])


def to_markdown(report: dict) -> str:
    parts = []
    slack, prs_ = report.get("slack"), report.get("prs")
    if slack:
        srcs = sorted({s for m in slack.values() for s in m["alerts"]["by_source"]})
        parts.append("## Alerts\n\n" + _table(
            ["Month", "Alerts", "Per day", *srcs, "Triggered", "Out of hours %", "Human reaction %", "Busiest day"],
            [[label, a["total"], a["per_day"], *(a["by_source"].get(s, 0) for s in srcs), a["triggered"],
              a["out_of_hours_pct"], a["human_reaction_pct"],
              f'{a["busiest_day"]["date"]} ({a["busiest_day"]["alerts"]})' if a["busiest_day"] else None]
             for label, a in ((l, m["alerts"]) for l, m in slack.items())]))
        parts.append("## Questions\n\n" + _table(
            ["Month", "Posts", "Askers", "Median replies", "No replies"],
            [[l, q["posts"], q["askers"], q["median_replies"], q["no_replies"]]
             for l, q in ((l, m["questions"]) for l, m in slack.items())]))
        notes = [f"- {l} {ch}: no messages on day(s) {', '.join(map(str, d))}"
                 for l, m in slack.items() for ch, d in m["days_without_messages"].items()]
        notes += [f'- {u["channel"]}: page ending '
                  f'{datetime.fromtimestamp(u["oldest_ts"], timezone.utc):%Y-%m-%d %H:%M} UTC '
                  f'has more history (cursor `{u["cursor"]}`)' for u in report.get("unfinished_pages", [])]
        if notes:
            parts.append("## Coverage gaps to check\n\n" + "\n".join(notes))
    if prs_:
        parts.append("## Bot PRs\n\n" + _table(
            ["Month", "Dependabot opened", "Dependabot merged", "Median days", "Cerebro opened", "Cerebro merged", "Median days"],
            [[f"{l} (partial)" if r.get("incomplete") else l,
              r["dependabot"]["opened"], r["dependabot"]["merged"], r["dependabot"]["median_days_to_merge"],
              r["cerebro"]["opened"], r["cerebro"]["merged"], r["cerebro"]["median_days_to_merge"]]
             for l, r in prs_.items()]))
        if any(r.get("incomplete") for r in prs_.values()):
            parts.append("_(partial): the GitHub search hit its 1,000-result search cap, "
                         "so that month may be undercounted._")
    return "\n\n".join(parts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=["prs", "slack", "all"])
    ap.add_argument("pages", nargs="*", help="saved Slack page files or directories")
    ap.add_argument("--months", type=int, default=6, help="last N full calendar months (default 6)")
    ap.add_argument("--from", dest="first", help="first month, YYYY-MM")
    ap.add_argument("--to", dest="last", help="last month, YYYY-MM")
    ap.add_argument("--format", choices=["json", "md"], default="json")
    ap.add_argument("--out", help="also write the JSON report here")
    ap.add_argument("--no-cache", action="store_true",
                    help="recount bot PRs for every month instead of reusing finished months")
    args = ap.parse_args(argv)

    if bool(args.first) != bool(args.last):
        ap.error("--from and --to go together")
    first, last = (args.first, args.last) if args.first else last_full_months(args.months, date.today())
    months = month_ranges(first, last)
    if not months:
        ap.error("empty month range")

    report = {"profile": config.PROFILE_NAME, "months": [m[0] for m in months]}
    if args.what in ("slack", "all"):
        if not args.pages:
            ap.error("slack metrics need saved page files or directories")
        pages = load_pages(args.pages)
        by_channel, unfinished = collect(pages)
        if not by_channel:
            ap.error("no Slack pages found in " + ", ".join(args.pages))
        report["slack"] = slack_metrics(by_channel, months, config.ALERT_CHANNELS,
                                        config.QUESTION_CHANNELS, config.TZ, config.CUTOFF_HOUR,
                                        read=coverage(pages))
        report["unfinished_pages"] = unfinished_in_range(unfinished, months, config.TZ)
    if args.what in ("prs", "all"):
        try:
            repos = set(prs.owned_repos(config.ORG, config.TEAM_SLUGS))
        except prs.IncompleteOwnership as e:
            print(f"warning: {e}", file=sys.stderr)
            repos = set()  # a partial list would undercount, and the counts get cached
        cached = load_pr_cache() if not args.no_cache else {}
        if not repos and not all(m[0] in cached for m in months):
            # every hit would be filtered out, and the zeros cached for good
            sys.exit("the team's repos couldn't be listed (check `gh auth status`): not counting PRs")
        report["prs"] = pr_metrics_cached(months, repos, config.ORG, use_cache=not args.no_cache)

    if args.out:
        with open(args.out, "w") as fh:
            json.dump(report, fh, indent=1)
    print(to_markdown(report) if args.format == "md" else json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
