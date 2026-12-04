import os

import pytest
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


# ---------- one way to start, one address ----------

def test_server_only_starts_through_superhero_start(tmp_path, monkeypatch):
    import subprocess
    import sys
    env = {**os.environ, "SUPERHERO_CACHE_DIR": str(tmp_path)}
    out = subprocess.run([sys.executable, "server.py"], cwd=superhero.HERE, env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 2 and "superhero start" in out.stderr
    assert not os.path.exists(os.path.join(tmp_path, "server.json"))


def test_start_launches_the_server_with_serve(monkeypatch, tmp_path):
    import jobs
    monkeypatch.setenv("SUPERHERO_CACHE_DIR", str(tmp_path))
    seen = {}
    monkeypatch.setattr(jobs, "alive", lambda: bool(seen))
    monkeypatch.setattr(jobs, "server_url", lambda: f"http://localhost:{jobs.PORT}")

    class Proc:
        def __init__(self, args, **_):
            seen["args"] = args

        def poll(self):
            return None
    monkeypatch.setattr(superhero.subprocess, "Popen", Proc)
    assert superhero.cmd_start(open_browser=False) == 0
    assert seen["args"][1:] == [os.path.join(superhero.HERE, "server.py"), "--serve"]


def test_start_gives_up_at_once_when_the_server_quits(monkeypatch, tmp_path):
    import jobs
    monkeypatch.setenv("SUPERHERO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "alive", lambda: False)

    class Dead:
        def __init__(self, *a, **k):
            pass

        def poll(self):
            return 1
    monkeypatch.setattr(superhero.subprocess, "Popen", Dead)
    monkeypatch.setattr(superhero.time, "sleep", lambda s: pytest.fail("waited for a dead server"))
    assert superhero.cmd_start(open_browser=False) == 1


def test_the_dashboard_always_uses_the_same_port():
    import inspect
    import jobs
    import server
    assert jobs.PORT == 8765
    assert inspect.signature(server.serve).parameters["port"].default == jobs.PORT
