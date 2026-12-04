"""The per-team profile mechanism: SUPERHERO_PROFILE selects a team's scope,
env overrides win for the two per-person fields, and an unknown profile fails
loudly. Each test reloads `config` under a controlled environment and restores
the default afterwards so the rest of the suite sees the normal config."""

import importlib
import os

import pytest

import config
import profiles

_FAKE = {
    "display_name": "Fake-team",
    "org": "fake-org",
    "github_login": "fake-login",
    "team_slugs": ["fake-slug"],
    "alert_channels": ["fake-alerts"],
    "question_channels": ["ask-fake"],
    "recap_channel": "fake-recap",
    "slack_archive_base": "https://fake.enterprise.slack.com",
    "pr_types": ["dependabot"],
    "spacelift_squads": ["fake-squad"],
    "spacelift_account_url": "https://fake-org.app.spacelift.io",
    "spacelift_profile": "fake-profile",
    "cutoff_hour": 9,
    "tz": "America/New_York",
}


def _reload(env):
    for k in ("SUPERHERO_PROFILE", "SUPERHERO_GITHUB_LOGIN", "SUPERHERO_SPACELIFT_PROFILE"):
        os.environ.pop(k, None)
    os.environ.update(env)
    return importlib.reload(config)


_KEYS = ("SUPERHERO_PROFILE", "SUPERHERO_GITHUB_LOGIN", "SUPERHERO_SPACELIFT_PROFILE")


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    """Register a fake team for the duration of the test, keep config off the
    real `gh`, then put back exactly the environment the suite had."""
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "gh-user\n", ""))
    before = {k: os.environ.get(k) for k in _KEYS}
    profiles.PROFILES["fake-team"] = _FAKE
    try:
        yield
    finally:
        profiles.PROFILES.pop("fake-team", None)
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        importlib.reload(config)


def test_default_profile_is_issuing_payments():
    cfg = _reload({})
    assert cfg.PROFILE_NAME == profiles.DEFAULT_PROFILE == "issuing-payments"
    assert cfg.ORG == "cko-issuing"
    assert cfg.RECAP_CHANNEL == "issuing-payments"


def test_selecting_a_profile_swaps_the_whole_scope():
    cfg = _reload({"SUPERHERO_PROFILE": "fake-team"})
    assert cfg.PROFILE_NAME == "fake-team"
    assert cfg.DISPLAY_NAME == "Fake-team"
    assert cfg.ORG == "fake-org"
    assert cfg.TEAM_SLUGS == ["fake-slug"]
    assert cfg.ALERT_CHANNELS == ["fake-alerts"]
    assert cfg.QUESTION_CHANNELS == ["ask-fake"]
    assert cfg.RECAP_CHANNEL == "fake-recap"
    assert cfg.SLACK_ARCHIVE_BASE == "https://fake.enterprise.slack.com"
    assert cfg.SPACELIFT_SQUADS == ["fake-squad"]
    assert cfg.SPACELIFT_ACCOUNT_URL == "https://fake-org.app.spacelift.io"
    assert cfg.CUTOFF_HOUR == 9 and cfg.TZ == "America/New_York"
    # per-person fields fall back to the team default when no env override
    assert cfg.GITHUB_LOGIN == "fake-login"
    assert cfg.SPACELIFT_PROFILE == "fake-profile"


def test_env_overrides_win_for_per_person_fields():
    cfg = _reload({
        "SUPERHERO_PROFILE": "fake-team",
        "SUPERHERO_GITHUB_LOGIN": "someone-else",
        "SUPERHERO_SPACELIFT_PROFILE": "their-spacectl",
    })
    assert cfg.GITHUB_LOGIN == "someone-else"
    assert cfg.SPACELIFT_PROFILE == "their-spacectl"
    # team scope is still the selected profile's
    assert cfg.ORG == "fake-org"


def test_omitted_pr_types_shows_all():
    profiles.PROFILES["fake-team"] = {**_FAKE}
    del profiles.PROFILES["fake-team"]["pr_types"]
    cfg = _reload({"SUPERHERO_PROFILE": "fake-team"})
    assert cfg.PR_TYPES is None  # filter_by_type treats this as "keep all"


def test_unknown_profile_exits_loudly():
    with pytest.raises(SystemExit) as exc:
        _reload({"SUPERHERO_PROFILE": "does-not-exist"})
    assert "does-not-exist" in str(exc.value)


def test_login_falls_back_to_the_gh_user():
    cfg = _reload({})
    assert cfg.GITHUB_LOGIN == "gh-user" and cfg.SPACELIFT_PROFILE == "cko-issuing"
