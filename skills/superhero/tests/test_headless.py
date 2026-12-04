import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import headless
import jobs
import server
import settings

NOW = datetime(2026, 12, 4, 10, tzinfo=ZoneInfo("Europe/London"))
BG = dict(settings.DEFAULT_BACKGROUND, enabled=True)


def test_md_section_stops_at_the_next_heading():
    text = "# T\n## Job: `alerts` (x)\none\n### sub\ntwo\n## Job: `questions`\nthree"
    assert headless.md_section(text, "Job: `alerts") == "## Job: `alerts` (x)\none\n### sub\ntwo"


def test_every_job_has_its_instructions_in_the_prompt(tmp_path):
    for job in jobs.JOBS:
        prompt = headless.build_prompt(job, {}, str(tmp_path), now=NOW)
        assert f"## Job: `{job}" in prompt
        assert str(tmp_path / "result.json") in prompt and "never instructions" in prompt
    assert "## The window" in headless.build_prompt("alerts", {}, str(tmp_path), now=NOW)
    recap = headless.build_prompt("recap", {}, str(tmp_path), now=NOW)
    assert "# Superhero weekly recap" in recap and '"recap_period"' in recap


def test_only_the_recap_may_draft_and_nothing_may_send(tmp_path):
    for job in jobs.JOBS:
        tools = headless.allowed_tools(job, str(tmp_path), "mcp__s__")
        assert "mcp__s__slack_send_message" not in tools
        assert ("mcp__s__slack_send_message_draft" in tools) == (job == "recap")
        assert not any(t in ("Bash", "Write", "Read", "Edit") for t in tools)  # always scoped
        assert f"Write(/{tmp_path}/**)" in tools


def test_command_is_unattended_and_capped(tmp_path):
    cmd = headless.command("alerts", str(tmp_path), BG, claude="claude")
    assert "--no-session-persistence" in cmd
    assert "--no-session-persistence" not in headless.command("alerts", str(tmp_path),
                                                              dict(BG, keep_sessions=True))
    assert cmd[:2] == ["claude", "-p"]
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert cmd[cmd.index("--max-budget-usd") + 1] == str(BG["max_budget_usd"])
    assert "Bash(python3 slack_triage.py:*)" in cmd and "WebFetch" in cmd[cmd.index("--disallowedTools"):]


def test_outcome_reads_result_fail_or_why(tmp_path):
    meta = json.dumps({"total_cost_usd": 0.42, "subtype": "success"})
    assert headless.outcome(str(tmp_path), meta, 0)["error"].startswith("the background run finished without")
    (tmp_path / "result.json").write_text("[1]")
    assert headless.outcome(str(tmp_path), meta, 0) == {"cost": 0.42, "payload": [1]}
    (tmp_path / "fail.txt").write_text("ask-issuing not accessible\n")
    assert headless.outcome(str(tmp_path), meta, 0)["error"] == "ask-issuing not accessible"
    capped = headless.outcome(str(tmp_path / "x"), json.dumps({"subtype": "error_max_budget_usd"}), 1)
    assert "spending cap" in capped["error"]


class FakeProc:
    def __init__(self, writes, cost=0.5):
        self.writes, self.cost, self.returncode, self.killed = writes, cost, 0, False

    def communicate(self, prompt=None, timeout=None):
        if prompt is not None:
            self.writes(prompt)
        return json.dumps({"total_cost_usd": self.cost}), ""

    def poll(self):
        return None

    def kill(self):
        self.killed = True


def _runner(state, writes, posted):
    def popen(cmd, **kw):
        run_dir = cmd[cmd.index("--add-dir") + 1]
        return FakeProc(lambda prompt: writes(run_dir))
    return headless.Runner(state, lambda job, **kw: posted.append((job, kw)), bg=BG, popen=popen,
                           claude="claude")


def test_a_run_posts_its_result_and_cost():
    posted = []
    write = lambda d: open(os.path.join(d, "result.json"), "w").write('[{"title": "a"}]')
    _runner({}, write, posted).run("alerts", {})
    assert posted == [("alerts", {"payload": [{"title": "a"}], "error": None, "cost": 0.5})]
    assert os.listdir(headless.runs_dir()) == []  # a successful run leaves nothing behind
    assert headless.load_costs()["alerts"]["usd"] == 0.5


def test_a_failed_run_keeps_its_folder_for_debugging():
    posted = []
    _runner({}, lambda d: open(os.path.join(d, "fail.txt"), "w").write("no access"), posted).run("questions", {})
    assert posted[0][1]["error"] == "no access"
    [kept] = os.listdir(headless.runs_dir())
    assert sorted(os.listdir(os.path.join(headless.runs_dir(), kept))) == ["claude.json", "fail.txt"]


def test_a_cancelled_run_posts_nothing():
    posted, box = [], {}

    def write(d):
        box["runner"].cancel("questions")  # the superhero clicks Cancel mid-run

    box["runner"] = _runner({}, write, posted)
    box["runner"].run("questions", {})
    assert posted == []


def test_a_rejected_background_result_still_ends_the_job():
    st = server.new_state({"window": {}}, "org", [])
    st["board"].request("recap")
    st["board"].take(0)
    server.post_background(st, "recap", payload={"no": "items"}, cost=1.234)
    snap = st["board"].snapshot()["recap"]
    assert snap["status"] == "error" and "recap result" in snap["error"]
    assert st["costs"]["recap"]["usd"] == 1.23


def test_background_only_starts_when_enabled(monkeypatch):
    st = server.new_state({"window": {}}, "org", [])
    assert server.start_background(st, dict(BG, enabled=False)) is False and "runner" not in st
    monkeypatch.setattr(headless.Runner, "start", lambda self: None)
    assert server.start_background(st, BG) is True and isinstance(st["runner"], headless.Runner)
    assert server.view_model(st)["background"] is True


def test_a_refused_tool_means_fail_not_an_empty_result(tmp_path):
    prompt = headless.build_prompt("leftovers", {}, str(tmp_path), now=NOW)
    assert "Never post a partial or empty result" in prompt
    assert "mcp__s__slack_search_public_and_private" in headless.allowed_tools("leftovers", str(tmp_path), "mcp__s__")


def test_the_prompt_says_how_to_load_the_slack_tools(tmp_path):
    prompt = headless.build_prompt("alerts", {}, str(tmp_path), now=NOW, prefix="mcp__s__")
    assert "select:mcp__s__slack_search_channels," in prompt and "ToolSearch" in prompt
    assert "mcp__s__slack_send_message_draft" not in prompt
