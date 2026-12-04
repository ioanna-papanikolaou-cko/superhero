"""Classify Slack alert messages as handled or unhandled by a human.

An alert is *handled* only if a human has engaged with it: a non-bot reply in
the thread, or a reaction added by at least one non-bot user. Bot replies and
bot-only reactions (e.g. alert wingman) never count as handling.

The raw message shape (assembled by the skill from Slack MCP results):
    {
      "ts": str, "text": str, "channel": str, "permalink": str,
      "replies":   [{"is_bot": bool}, ...],
      "reactions": [{"users_are_bot": [bool, ...]}, ...],
    }
"""

import sys
import json

import config


def make_permalink(channel_id: str, ts: str) -> str:
    """Build a Slack archive permalink from a channel id and message ts.

    Slack's canonical form is <base>/archives/<channel_id>/p<ts-without-dot>.
    Returns "" if either id is missing.
    """
    if not channel_id or not ts:
        return ""
    return f"{config.SLACK_ARCHIVE_BASE}/archives/{channel_id}/p{ts.replace('.', '')}"


def is_handled(message: dict) -> bool:
    if any(not r.get("is_bot", False) for r in message.get("replies", [])):
        return True
    for reaction in message.get("reactions", []):
        if any(not is_bot for is_bot in reaction.get("users_are_bot", [])):
            return True
    return False


def select_unhandled(messages: list[dict]) -> list[dict]:
    rows = []
    for m in messages:
        if is_handled(m):
            continue
        rows.append({
            "title": _first_line(m.get("text", "")),
            "channel": m.get("channel", ""),
            "ts": m.get("ts", ""),
            "permalink": make_permalink(m.get("channel_id", ""), m.get("ts", "")),
        })
    return rows


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return text.strip()


if __name__ == "__main__":
    # python3 slack_triage.py <raw.json> [--out <rows.json>]
    with open(sys.argv[1]) as fh:
        data = json.load(fh)
    rows = select_unhandled(data)
    if len(sys.argv) > 3 and sys.argv[2] == "--out":
        with open(sys.argv[3], "w") as fh:
            json.dump(rows, fh)
        print(f"{len(rows)} unhandled alert(s) written to {sys.argv[3]}")
    else:
        json.dump(rows, sys.stdout)
