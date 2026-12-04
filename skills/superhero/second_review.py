"""The 'awaiting your 2nd reviewer' cut of the PR data: Dependabot/Cerebro PRs
the current user approved that still need another approval and aren't blocked by
something a second review can't fix. Plus the copy-paste Slack nudge text."""

_BOT_TYPES = {"dependabot", "cerebro"}


def awaiting_second_review(rows: list[dict], login: str) -> list[dict]:
    return [
        r for r in rows
        if login in (r.get("approvers") or [])
        and r.get("approvals", 0) < r.get("required", 0)
        and r.get("type") in _BOT_TYPES
        and r.get("checks") != "failing"
        and r.get("mergeable") != "conflicts"
    ]


def nudge_text(rows: list[dict]) -> str:
    if not rows:
        return ""
    lines = ["👋 These Dependabot/Cerebro PRs have my approval and just need a second "
             "reviewer — could someone take a look?"]
    for r in rows:
        lines.append(f"• {r.get('repo', '')} — {r.get('title', '')}: {r.get('url', '')}")
    return "\n".join(lines)
