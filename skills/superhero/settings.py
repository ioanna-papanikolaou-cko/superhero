"""The superhero's own settings, kept in one small file that `superhero setup` writes.

    ~/.config/superhero/settings.json      (SUPERHERO_SETTINGS overrides the path)

A terminal command can't see the Claude Code plugin's settings, so this file is
how `superhero start` knows the team profile, the GitHub login and the Spacelift
profile. Environment variables still win (the `/superhero` skill exports the
plugin's settings that way), so the order is: env > this file > the team profile.

`background` controls the Slack jobs the server runs by itself with `claude -p`
(see headless.py). Off by default: setup asks.
"""

import json
import os

DEFAULT_BACKGROUND = {
    "enabled": False,
    "model": "sonnet",
    "max_budget_usd": 2.0,
    # The Slack connector's tool prefix in Claude Code. claude.ai's Slack
    # connector shows up as mcp__claude_ai_Slack__<tool>.
    "slack_tool_prefix": "mcp__claude_ai_Slack__",
    "timeout_minutes": 15,
    # Keep Claude Code's transcript of each run (it holds the Slack text the run
    # read). Off: nothing is kept once a run ends. Turn on only to debug a run.
    "keep_sessions": False,
}

PERSON_KEYS = ("team_profile", "github_login", "spacelift_profile")


def path() -> str:
    return os.environ.get("SUPERHERO_SETTINGS") or os.path.join(
        os.path.expanduser("~"), ".config", "superhero", "settings.json")


def load() -> dict:
    """The saved settings with defaults filled in. A missing or broken file is
    the same as an empty one, so a fresh machine just uses the defaults."""
    try:
        with open(path()) as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            raw = {}
    except (OSError, ValueError):
        raw = {}
    out = {k: str(raw.get(k) or "") for k in PERSON_KEYS}
    bg = raw.get("background") if isinstance(raw.get("background"), dict) else {}
    out["background"] = {**DEFAULT_BACKGROUND, **{k: v for k, v in bg.items() if k in DEFAULT_BACKGROUND}}
    return out


def save(values: dict) -> str:
    """Write the settings owner-only and atomically. Returns the path."""
    p = path()
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    clean = {k: str(values.get(k) or "") for k in PERSON_KEYS}
    clean["background"] = {**DEFAULT_BACKGROUND, **(values.get("background") or {})}
    tmp = f"{p}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(clean, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, p)
    return p


def person(key: str, env_var: str) -> str:
    """One per-person setting: the environment first, then this file."""
    return os.environ.get(env_var) or load().get(key, "")
