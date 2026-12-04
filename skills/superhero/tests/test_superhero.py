import superhero
import settings


def _answers(*values):
    it = iter(values)
    return lambda prompt: next(it)


def test_ask_falls_back_to_the_default():
    assert superhero.ask("Team", "x", _answers("")) == "x"
    assert superhero.ask_yes("On?", True, _answers("")) is True
    assert superhero.ask_yes("On?", True, _answers("no")) is False


def test_setup_saves_what_was_chosen(monkeypatch):
    monkeypatch.setattr(superhero, "check_tools", lambda: {"python": True, "gh": True,
                                                           "spacectl": True, "claude": True})
    monkeypatch.setattr(superhero, "_gh_login", lambda: "gh-me")
    monkeypatch.setattr(superhero, "slack_test", lambda *a: (True, "found #x"))
    monkeypatch.setattr(superhero.shutil, "which", lambda name: "/bin/" + name)  # command already on PATH
    # team, login, spacelift, background on, model, cap, test slack
    rc = superhero.cmd_setup(_answers("nope", "issuing-payments", "", "me-sl", "y", "", "1.5", "y"))
    assert rc == 0
    got = settings.load()
    assert got["team_profile"] == "issuing-payments" and got["github_login"] == "gh-me"
    assert got["spacelift_profile"] == "me-sl"
    assert got["background"]["enabled"] is True and got["background"]["max_budget_usd"] == 1.5


def test_setup_turns_background_off_when_slack_fails(monkeypatch):
    monkeypatch.setattr(superhero, "check_tools", lambda: {"python": True, "gh": True,
                                                           "spacectl": True, "claude": True})
    monkeypatch.setattr(superhero, "_gh_login", lambda: "gh-me")
    monkeypatch.setattr(superhero, "slack_test", lambda *a: (False, "no Slack access"))
    monkeypatch.setattr(superhero.shutil, "which", lambda name: "/bin/" + name)
    superhero.cmd_setup(_answers("", "", "", "y", "", "", "y", "n"))
    assert settings.load()["background"]["enabled"] is False
