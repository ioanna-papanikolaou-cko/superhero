import json
import os

import settings


def test_missing_file_gives_defaults():
    got = settings.load()
    assert got["team_profile"] == "" and got["background"] == settings.DEFAULT_BACKGROUND


def test_save_is_owner_only_and_round_trips():
    path = settings.save({"team_profile": "issuing-payments", "github_login": "me",
                          "background": {"enabled": True, "model": "opus"}})
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    got = settings.load()
    assert got["team_profile"] == "issuing-payments" and got["github_login"] == "me"
    assert got["background"]["enabled"] is True and got["background"]["model"] == "opus"
    assert got["background"]["max_budget_usd"] == settings.DEFAULT_BACKGROUND["max_budget_usd"]


def test_broken_file_and_unknown_keys_are_ignored():
    with open(settings.path(), "w") as fh:
        fh.write("{not json")
    assert settings.load()["background"]["enabled"] is False
    with open(settings.path(), "w") as fh:
        json.dump({"background": {"enabled": True, "surprise": 1}}, fh)
    assert "surprise" not in settings.load()["background"]


def test_environment_wins_over_the_file(monkeypatch):
    settings.save({"github_login": "from-file"})
    monkeypatch.delenv("SUPERHERO_GITHUB_LOGIN", raising=False)
    assert settings.person("github_login", "SUPERHERO_GITHUB_LOGIN") == "from-file"
    monkeypatch.setenv("SUPERHERO_GITHUB_LOGIN", "from-env")
    assert settings.person("github_login", "SUPERHERO_GITHUB_LOGIN") == "from-env"
