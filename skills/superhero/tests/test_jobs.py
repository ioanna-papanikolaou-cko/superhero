import json
import threading
from datetime import date, datetime

import jobs
import metrics
import prs
import server
import spacelift


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_request_queues_once_and_take_marks_running():
    b = jobs.Board()
    assert b.request("alerts") is True
    assert b.request("alerts") is False  # already queued
    assert b.request("nope") is False
    assert b.take(0) == [{"job": "alerts", "args": {}}]
    assert b.snapshot()["alerts"]["status"] == "running"
    assert b.take(0) == []  # nothing left to hand out


def test_take_blocks_until_a_job_is_requested():
    b = jobs.Board()
    got = []
    t = threading.Thread(target=lambda: got.extend(b.take(5)))
    t.start()
    b.request("questions")
    t.join(2)
    assert got == [{"job": "questions", "args": {}}]


def test_finish_stamps_and_error_marks_failed():
    b = jobs.Board()
    b.request("alerts")
    b.take(0)
    b.finish("alerts", now=datetime.now().replace(hour=9, minute=41))  # today: time only
    assert b.snapshot()["alerts"] == {"status": "done", "stamp": "09:41", "error": None, "args": {}}
    b.finish("questions", error="Slack down")
    assert b.snapshot()["questions"]["status"] == "error"
    assert not b.active()


def test_cancel_returns_to_idle_or_previous_result():
    b = jobs.Board()
    b.request("alerts")
    b.cancel("alerts")
    assert b.snapshot()["alerts"]["status"] == "idle"
    b.finish("alerts")
    b.request("alerts")
    b.cancel("alerts")
    assert b.snapshot()["alerts"]["status"] == "done"  # the earlier result stands


def test_listening_follows_the_waiting_session():
    clock = Clock()
    b = jobs.Board(clock=clock)
    assert b.listening() is False  # nobody has ever waited
    b.take(0)  # a session polled and left
    assert b.listening() is True
    clock.t += jobs.LISTEN_GRACE + 1
    assert b.listening() is False
    b.request("alerts")
    b.take(0)  # a session picked a job up and is working on it
    clock.t += 10_000
    assert b.listening() is True


def test_normalise_section_accepts_rows_or_section():
    assert jobs.normalise_section([{"a": 1}]) == {"rows": [{"a": 1}], "error": None}
    assert jobs.normalise_section({"rows": [], "note": "no recap"}) == {
        "rows": [], "error": None, "note": "no recap"}
    assert jobs.normalise_section("junk")["error"]


def test_format_job_includes_args():
    assert jobs._format_job({"job": "alerts", "args": {}}) == "alerts"
    assert jobs._format_job({"job": "metrics", "args": {"months": 6}}) == "metrics --months 6"


# ---------- server: instant start + job endpoints ----------

def _state(model=None):
    m = {"window": {"start": "2026-11-27T17:00:00+00:00", "end": "2026-12-03T09:00:00+00:00"}}
    m.update(model or {})
    return server.new_state(m, "cko-issuing", ["payments"])


def _post(state, path, body):
    status, _ctype, out = server._route_post(path, "localhost", json.dumps(body).encode(), state)
    return status, json.loads(out)


def test_page_renders_before_any_gather():
    # nothing is patched: serving "/" must not touch gh, spacectl, or Slack
    status, ctype, body = server._route("/", "localhost", _state())
    html = body.decode()
    assert status == 200 and "html" in ctype
    assert 'data-job="slack"' in html and "window.__LIVE_LOADED__ = false" in html


def test_preloaded_sections_start_as_done():
    st = _state({"alerts": [{"title": "t", "channel": "c", "ts": "1", "permalink": "p"}]})
    assert st["board"].snapshot()["alerts"]["status"] == "done"
    assert st["model"]["alerts"]["rows"][0]["title"] == "t"


def test_run_then_result_fills_the_section():
    st = _state()
    status, out = _post(st, "/jobs/run", {"job": "alerts"})
    assert status == 200 and out["active"] is True
    assert "Waiting for a Claude session" in out["sections"]["alerts"]
    assert st["board"].take(0) == [{"job": "alerts", "args": {}}]
    rows = [{"title": "Elevated declines", "channel": "c", "ts": "1793450400", "permalink": "http://s/a"}]
    assert _post(st, "/jobs/result", {"job": "alerts", "payload": rows})[1] == {"ok": True}
    _s, _c, body = server._route("/state", "localhost", st)
    state = json.loads(body)
    assert "Elevated declines" in state["sections"]["alerts"] and state["active"] is False
    assert state["nav"]["alerts"] == {"n": "1", "state": "done"}


def test_failed_result_shows_error():
    st = _state()
    _post(st, "/jobs/run", {"job": "questions"})
    _post(st, "/jobs/result", {"job": "questions", "error": "ask-issuing not accessible"})
    assert "ask-issuing not accessible" in server.state_payload(st)["sections"]["questions"]


def test_cancel_drops_the_job():
    st = _state()
    _post(st, "/jobs/run", {"job": "leftovers"})
    _status, out = _post(st, "/jobs/cancel", {"job": "leftovers"})
    assert out["active"] is False and "is-unchecked" in out["sections"]["leftovers"]  # back out of sight


def test_result_for_unknown_job_is_rejected():
    assert _post(_state(), "/jobs/result", {"job": "nope", "payload": []})[1]["ok"] is False


def test_job_endpoints_reject_foreign_host():
    st = _state()
    assert server._route("/state", "evil.example.com", st)[0] == 403
    assert server._route_post("/jobs/run", "evil.example.com", b"{}", st)[0] == 403


def test_jobs_next_returns_queued_jobs():
    st = _state()
    _post(st, "/jobs/run", {"job": "alerts"})
    _s, _c, body = server._route("/jobs/next?wait=0", "localhost", st)
    assert json.loads(body) == {"jobs": [{"job": "alerts", "args": {}}]}


def test_first_refresh_reuses_the_startup_gather(monkeypatch):
    calls = []
    monkeypatch.setattr(prs, "list_team_repos", lambda org, slugs: {"authorization": {}})
    monkeypatch.setattr(prs, "list_for_repos",
                        lambda org, repo_map: calls.append(1) or {"rows": [], "error": None})
    monkeypatch.setattr(spacelift, "gather", lambda squads: {"drifts": {"rows": [], "error": None}})
    st = _state()
    server.warm(st)
    assert st["model"]["prs"] == {"rows": [], "error": None} and st["model"]["live_stamp"]
    server._route("/refresh?initial=1", "localhost", st)  # the page's first ask: no second gather
    assert len(calls) == 1
    server._route("/refresh", "localhost", st)  # the Refresh button: gathers again
    assert len(calls) == 2


def test_warm_failure_becomes_a_banner_not_a_dead_page(monkeypatch):
    def boom(org, slugs):
        raise RuntimeError("gh exploded")
    monkeypatch.setattr(prs, "list_team_repos", boom)
    st = _state()
    server.warm(st)
    assert "gh exploded" in st["model"]["prs"]["error"]
    assert st["warm"].is_set()


def test_metrics_run_counts_prs_per_month_and_takes_the_slack_report(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERHERO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(metrics, "pr_metrics",
                        lambda months, repos, org, search: {m[0]: {"dependabot": {}, "cerebro": {}} for m in months})
    st = _state()
    st["repo_map"] = {"authorization": {"branch": "main", "teams": []}}
    st["warm"].set()
    st["metrics"].update(months=2, run_id=1)
    server.run_pr_metrics(st, 2, 1, today=date(2026, 12, 3))
    assert st["metrics"]["prs"]["status"] == "done"
    assert list(st["metrics"]["prs"]["data"]) == ["2026-10", "2026-11"]
    assert _post(st, "/jobs/result", {"job": "metrics", "payload": {"nope": 1}})[1]["ok"] is False
    assert _post(st, "/jobs/result", {"job": "metrics", "payload": {"slack": {}}})[1]["ok"] is True


def test_metrics_request_carries_months_to_the_waiter(monkeypatch):
    monkeypatch.setattr(server, "run_pr_metrics", lambda *a, **k: None)
    st = _state()
    _post(st, "/jobs/run", {"job": "metrics", "months": 3})
    assert st["board"].take(0) == [{"job": "metrics", "args": {"months": 3}}]


def test_finished_months_are_counted_once_then_served_from_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERHERO_CACHE_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(metrics, "pr_metrics",
                        lambda months, repos, org, search: calls.append(months[0][0]) or {months[0][0]: {"n": 1}})
    months = metrics.month_ranges("2026-11", "2026-12")
    first = metrics.pr_metrics_cached(months, set(), "o", today=date(2026, 12, 3))
    again = metrics.pr_metrics_cached(months, set(), "o", today=date(2026, 12, 3))
    assert first == again == {"2026-11": {"n": 1}, "2026-12": {"n": 1}}
    # November is finished: counted once. December is still running: recounted.
    assert calls == ["2026-11", "2026-12", "2026-12"]


def test_rate_limit_shows_as_a_note_on_the_progress_line():
    import render
    view = {"served": True, "jobs": {"metrics": {"status": "running"}},
            "metrics": {"months": 3, "prs": {"status": "running", "done": 0, "total": 3, "data": {},
                                             "note": "GitHub is rate limiting, retrying"}}}
    assert "0 of 3 months. GitHub is rate limiting, retrying" in render.metrics_body(view)


def test_spacelift_sign_in_runs_login_then_reloads_drifts(monkeypatch):
    monkeypatch.setattr(spacelift, "login", lambda: {"ok": True, "error": None})
    monkeypatch.setattr(spacelift, "gather", lambda squads: {"drifts": {"rows": [], "error": None}})
    st = _state()
    st["login"] = {"status": "running"}
    server.run_spacelift_login(st)
    _s, _c, body = server._route("/login/spacelift", "localhost", st)
    out = json.loads(body)
    assert out["status"] == "ok" and out["drifts"]["drifts_error"] is None
    assert st["model"]["drifts"] == {"rows": [], "error": None, "unchecked": []}  # a reload shows no banner


def test_spacelift_sign_in_failure_is_reported(monkeypatch):
    monkeypatch.setattr(spacelift, "login", lambda: {"ok": False, "error": "not completed"})
    st = _state()
    st["login"] = {"status": "running"}
    server.run_spacelift_login(st)
    assert st["login"] == {"status": "error", "error": "not completed"}


def test_spacelift_sign_in_post_starts_once(monkeypatch):
    started = []
    monkeypatch.setattr(server, "run_spacelift_login", lambda state: started.append(1))
    st = _state()
    assert _post(st, "/login/spacelift", {})[1] == {"status": "running"}
    assert _post(st, "/login/spacelift", {})[1] == {"status": "running"}  # already in flight
    import time
    time.sleep(0.05)
    assert started == [1]
    assert server._route_post("/login/spacelift", "evil.example.com", b"{}", st)[0] == 403



class _H(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def test_actions_need_the_instance_token():
    st = _state()
    st["token"] = "s3cret"
    ok = _H({"X-Superhero-Token": "s3cret", "Origin": "http://localhost:5000"})
    assert server._authorized("POST", "/merge", ok, st)
    assert not server._authorized("POST", "/merge", _H(), st)  # another site's form post
    assert not server._authorized("POST", "/merge", _H({"X-Superhero-Token": "nope"}), st)
    assert not server._authorized("POST", "/merge", _H({"X-Superhero-Token": "s3cret",
                                                         "Origin": "https://evil.example"}), st)
    assert not server._authorized("GET", "/jobs/next?wait=0", _H(), st)
    assert server._authorized("GET", "/state", _H(), st)  # reads stay open: other sites can't read them


def test_page_sends_its_token_and_the_port_file_is_private(tmp_path, monkeypatch):
    import os
    import stat
    st = _state()
    st["token"] = "s3cret"
    html = server._route("/", "localhost", st)[2].decode()
    assert "X-Superhero-Token" in html and '"s3cret"' in html
    jobs.write_port_file("http://localhost:5000/", 1, "s3cret")
    assert stat.S_IMODE(os.stat(jobs.port_file()).st_mode) == 0o600
    assert jobs._server() == ("http://localhost:5000", "s3cret")
    jobs.write_port_file("http://evil.example:80/", 1, "x")
    assert jobs._server() is None  # only a loopback server is trusted
