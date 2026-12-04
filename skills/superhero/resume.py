"""Weekly recap helpers: period, title line, and the machine-readable leftovers
block that the posted recap carries (and that next week's dashboard parses)."""

import json
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config

RECAP_TITLE_PREFIX = "🦸 Superhero recap — week of "
# The leftovers live as a readable Slack bullet list under this heading. Parsing
# keys off the heading + the per-kind emoji, so the message stays human-readable
# (no HTML-comment markers) while next week's dashboard can still lift the items.
LEFTOVERS_HEADING = "🧩 Leftovers — over to you, next hero:"

_KIND_EMOJI = {"pr": "🤖", "question": "❓", "alert": "🚨", "drift": "🏗️", "note": "📝"}
_EMOJI_KIND = {v: k for k, v in _KIND_EMOJI.items()}
_LINK = re.compile(r"<([^|>]+)\|(.*)>$")


def _to_london(dt: datetime) -> datetime:
    tz = ZoneInfo(config.TZ)
    return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)


def recap_period(now: datetime):
    """The superhero week containing `now`, London-aware: (start, end) where
    start is Monday 09:00 and end is the next Monday 09:00.

    Running before 09:00 on a Monday still belongs to the week that is ending, so
    the anchor rolls back to the previous Monday in that case. The 09:00 is a
    wall-clock time built in-zone, so it stays 09:00 across DST transitions.
    """
    now = _to_london(now)
    monday = now - timedelta(days=now.weekday())  # Monday of this calendar week
    anchor = datetime(monday.year, monday.month, monday.day, 9, 0, tzinfo=ZoneInfo(config.TZ))
    if anchor > now:  # e.g. Monday before 09:00 — still wrapping the prior week
        anchor -= timedelta(days=7)
    return anchor, anchor + timedelta(days=7)


def recap_title(when: datetime) -> str:
    """Titled by the Monday the superhero week started, whatever day it is drafted."""
    return RECAP_TITLE_PREFIX + recap_period(when)[0].strftime("%-d %b %Y")


# Leftovers read in this order: what people are waiting on first, noise last.
_KIND_ORDER = ("question", "pr", "drift", "alert", "note")
LABEL_MAX = 90


def short_label(text: str, limit: int = LABEL_MAX) -> str:
    """A leftover's text as a short, clean Slack link label: no bold/emoji
    codes pasted from alert titles, no characters that break <url|label>, and
    cut at a word boundary so a monitor description can't run for two lines."""
    t = re.sub(r":[a-z0-9_+-]+:", "", str(text or ""))
    t = t.replace("*", "").replace("|", "/").replace("<", "‹").replace(">", "›")
    t = re.sub(r"\s+", " ", t).strip(" -—")
    if len(t) > limit:
        t = t[:limit - 1].rsplit(" ", 1)[0].rstrip(",;:—- ") + "…"
    return t


def leftovers_block(items: list[dict]) -> str:
    """A readable Slack bullet list of leftovers under LEFTOVERS_HEADING.

    Each item is `• <emoji> <url|text>` (a Slack link), or `• <emoji> text` for a
    note / an item without a link — human-readable in Slack, still parseable.
    A grouped item ({"text", "links": [{"url", "label"}, ...]}, e.g. alerts of one
    family) keeps every member's link, so each can be re-checked next week:
    `• 🚨 Visa Bifrost: 3 untouched: <u1|declines>, <u2|disconnections>, …`.
    """
    lines = [LEFTOVERS_HEADING]
    rank = {k: i for i, k in enumerate(_KIND_ORDER)}
    for it in sorted(items, key=lambda it: rank.get(it.get("kind", "note"), len(rank))):
        kind = it.get("kind", "note")
        text = short_label(it.get("text", ""))
        url = it.get("url", "")
        emoji = _KIND_EMOJI.get(kind, _KIND_EMOJI["note"])
        links = [lk for lk in it.get("links") or [] if lk.get("url")]
        if links:
            parts = ", ".join(f"<{lk['url']}|{short_label(lk.get('label') or 'link', 30)}>" for lk in links)
            lines.append(f"• {emoji} {text}: {parts}")
        elif kind == "note" or not url:
            lines.append(f"• {emoji} {text}")
        else:
            lines.append(f"• {emoji} <{url}|{text}>")
    return "\n".join(lines)


def parse_leftovers(text: str) -> list[dict]:
    """Extract leftover items from a recap message's leftovers list.

    Tolerant: returns [] if the heading isn't present, and silently skips any
    line that isn't a recognizable bullet, so hand edits to the prose can't
    break next week's handoff.
    """
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if LEFTOVERS_HEADING in ln)
    except StopIteration:
        return []
    items = []
    for raw in lines[start + 1:]:
        line = raw.strip()
        if not line.startswith("•"):
            continue
        body = line[1:].strip()
        kind = next((k for em, k in _EMOJI_KIND.items() if body.startswith(em)), None)
        if kind is None:
            continue
        body = body[len(_KIND_EMOJI[kind]):].strip()
        links = _MRKDWN_LINK.findall(body)
        m = _LINK.match(body)
        if len(links) > 1 or (links and not m):
            # a grouped item: text before the links, every member link kept
            head = body.split("<", 1)[0].strip().rstrip(":").strip()
            items.append({"kind": kind, "text": head, "url": links[0][0],
                          "links": [{"url": u, "label": lb} for u, lb in links]})
        elif m:
            items.append({"kind": kind, "text": m.group(2), "url": m.group(1)})
        elif body:
            items.append({"kind": kind, "text": body, "url": ""})
    return items


_MRKDWN_LINK = re.compile(r"<(https?://[^|>]+)\|([^>]+)>")


def to_html(text: str) -> str:
    """The recap as rich text for pasting into Slack. Slack's composer does not
    understand the API's mrkdwn (`<url|label>` stays literal when pasted), but it
    does keep links, bold and italics from pasted HTML."""
    from html import escape as esc
    out = []
    for line in text.splitlines():
        # bold/italic apply to text only: anchors go in afterwards from
        # placeholders, so a URL like .../_support_/... is never rewritten
        anchors, parts, last = [], [], 0
        for m in _MRKDWN_LINK.finditer(line):
            parts.append(esc(line[last:m.start()]))
            parts.append(f"\x00{len(anchors)}\x00")
            label = esc(m.group(2))
            label = re.sub(r"(?<![\w*])\*([^*]+?)\*(?![\w*])", r"<b>\1</b>", label)
            label = re.sub(r"(?<![\w_])_([^_]+?)_(?![\w_])", r"<i>\1</i>", label)
            anchors.append(f'<a href="{esc(m.group(1), quote=True)}">{label}</a>')
            last = m.end()
        parts.append(esc(line[last:]))
        h = "".join(parts)
        h = re.sub(r"(?<![\w*])\*([^*\n]+?)\*(?![\w*])", r"<b>\1</b>", h)
        h = re.sub(r"(?<![\w_])_([^_\n]+?)_(?![\w_])", r"<i>\1</i>", h)
        h = re.sub("\x00([0-9]+)\x00", lambda mm: anchors[int(mm.group(1))], h)
        out.append(h)
    return '<meta charset="utf-8">' + "<br>".join(out)


def copy_rich(text: str, run=None) -> None:
    """Put the recap on the macOS clipboard as rich text (plus plain text)."""
    import subprocess
    run = run or subprocess.run
    hexed = to_html(text).encode("utf-8").hex()
    plain = text.replace("\\", "\\\\").replace('"', '\\"')
    script = f'set the clipboard to {{«class HTML»:«data HTML{hexed}», string:"{plain}"}}'
    run(["osascript", "-e", script], check=True, capture_output=True)


def _read(path: str) -> str:
    with open(path) as fh:
        return fh.read()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "title":
        print(recap_title(datetime.fromisoformat(sys.argv[2]) if len(sys.argv) > 2
                          else datetime.now(ZoneInfo(config.TZ))))
    elif cmd == "block":
        print(leftovers_block(json.loads(_read(sys.argv[2]))))
    elif cmd == "copy":
        copy_rich(_read(sys.argv[2]))
        print("recap copied as rich text: paste it into Slack")
    elif cmd == "parse":
        json.dump(parse_leftovers(_read(sys.argv[2])), sys.stdout)
    else:
        sys.exit("usage: resume.py title <iso> | block <items.json> | copy <recap.txt> | parse <file>")
