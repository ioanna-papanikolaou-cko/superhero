"""Active superhero configuration, resolved from the selected team profile.

Scope lives per team in `profiles.py`. Pick the active team with the
SUPERHERO_PROFILE environment variable (defaults to profiles.DEFAULT_PROFILE):

    export SUPERHERO_PROFILE=my-team

`superhero setup` saves the profile and the per-person fields in
~/.config/superhero/settings.json (see settings.py). The environment still wins,
and the per-person fields can be overridden without editing profiles.py:

    export SUPERHERO_GITHUB_LOGIN=my-login
    export SUPERHERO_SPACELIFT_PROFILE=me

Every name below is read from the active profile, so the rest of the skill keeps
importing `config.X` unchanged. To add a team, edit `profiles.py`.
"""

import os
import subprocess
from urllib.parse import urlparse

import profiles
import settings

# Which team profile is active this run: env, then `superhero setup`'s file, then the default.
PROFILE_NAME = settings.person("team_profile", "SUPERHERO_PROFILE") or profiles.DEFAULT_PROFILE
try:
    _P = profiles.PROFILES[PROFILE_NAME]
except KeyError:
    raise SystemExit(
        f"Unknown SUPERHERO_PROFILE {PROFILE_NAME!r}. "
        f"Known profiles: {', '.join(sorted(profiles.PROFILES))}. "
        f"Add one in profiles.py, or unset SUPERHERO_PROFILE to use the default."
    )

# --- Team scope (from the active profile) ---
DISPLAY_NAME = _P["display_name"]
ORG = _P["org"]
TEAM_SLUGS = list(_P["team_slugs"])
ALERT_CHANNELS = list(_P["alert_channels"])
QUESTION_CHANNELS = list(_P["question_channels"])
RECAP_CHANNEL = _P["recap_channel"]
SLACK_ARCHIVE_BASE = _P["slack_archive_base"]

# PR types shown in the dashboard; None/[] means show every open PR.
PR_TYPES = _P.get("pr_types")
if PR_TYPES is not None:
    PR_TYPES = list(PR_TYPES)

SPACELIFT_SQUADS = list(_P["spacelift_squads"])
SPACELIFT_ACCOUNT_URL = _P["spacelift_account_url"]

# Off-call window: evening cutoff hour, interpreted in TZ.
CUTOFF_HOUR = _P["cutoff_hour"]
TZ = _P["tz"]

# --- Per-person: env (the plugin's settings) > settings.json > profile > a fallback ---
def _gh_login() -> str:
    """Whoever `gh` is signed in as; "" when gh is missing or signed out."""
    try:
        out = subprocess.run(["gh", "api", "user", "--jq", ".login"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


GITHUB_LOGIN = (settings.person("github_login", "SUPERHERO_GITHUB_LOGIN") or _P.get("github_login") or _gh_login())
# A spacectl profile name. The server reads with whichever profile is selected;
# the name only matters for the sign-in button, so the account's own name
# ("cko-issuing" for cko-issuing.app.spacelift.io) is a fine default.
SPACELIFT_PROFILE = (settings.person("spacelift_profile", "SUPERHERO_SPACELIFT_PROFILE") or _P.get("spacelift_profile")
                     or (urlparse(SPACELIFT_ACCOUNT_URL).hostname or "spacelift").split(".")[0])
