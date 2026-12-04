import json as _json
from datetime import datetime

import merge
import prs
import server
import spacelift


def test_list_for_repos_skips_resolution(monkeypatch):
    def boom(*a):
        raise AssertionError("should not re-resolve ownership")
    monkeypatch.setattr(prs, "list_team_repos", boom)
    monkeypatch.setattr(prs, "open_prs", lambda org, repo: [
        {"url": "u", "title": "Bump x", "author": {"login": "app/dependabot"}, "reviews": [],
         "statusCheckRollup": [], "mergeable": "MERGEABLE", "createdAt": "", "updatedAt": ""}])
    monkeypatch.setattr(prs, "required_approvals", lambda *a: 2)
    out = prs.list_for_repos("cko-issuing", {"authorization": {"branch": "main", "teams": ["scheme"]}})
    assert out["error"] is None
    assert out["rows"][0]["type"] == "dependabot" and out["rows"][0]["team"] == "scheme"


def test_refresh_payload_shape(monkeypatch):
    monkeypatch.setattr(prs, "list_for_repos", lambda *a: {"rows": [], "error": None})
    monkeypatch.setattr(spacelift, "gather", lambda *a: {"drifts": {"rows": [], "error": None}})
    p = server.refresh_payload("cko-issuing", {}, ["payments"], datetime(2026, 11, 2, 14, 30))
    assert set(p) >= {"pr_rows", "pr_controls_html", "drifts_html", "stamp"}
    assert "deployments_html" not in p
    assert p["stamp"] == "14:30"


def test_route_refresh_returns_json(monkeypatch):
    monkeypatch.setattr(server, "refresh_payload",
                        lambda *a: {"pr_rows": [], "stamp": "09:00", "pr_error": None})
    state = {"html": "<h1>hi</h1>", "org": "o", "repo_map": {}, "squads": ["payments"]}
    status, ctype, body = server._route("/refresh", "localhost", state)
    import json as _j
    assert status == 200 and "json" in ctype and _j.loads(body)["stamp"] == "09:00"


def test_route_serves_page_and_404s_unknown():
    state = {"html": "<h1>hi</h1>", "org": "o", "repo_map": {}, "squads": []}
    assert server._route("/", "localhost", state)[0] == 200
    assert server._route("/nope", "localhost", state)[0] == 404


def test_route_rejects_foreign_host():
    state = {"html": "x", "org": "o", "repo_map": {}, "squads": []}
    assert server._route("/refresh", "evil.example.com", state)[0] == 403


def test_route_post_merge_calls_merge_and_returns_json(monkeypatch):
    seen = {}

    def fake_merge(url, method, org, head=None):
        seen.update(url=url, method=method, org=org)
        return {"ok": True, "error": None}
    monkeypatch.setattr(merge, "merge_pr", fake_merge)
    url = "https://github.com/cko-issuing/authorization/pull/5"
    state = {"html": "", "org": "cko-issuing", "repo_map": {}, "squads": [],
             "model": {"prs": {"rows": [{"url": url, "head": "a" * 40}]}}}
    body = _json.dumps({"url": url, "head": "a" * 40}).encode()
    status, ctype, out = server._route_post("/merge", "localhost", body, state)
    assert status == 200 and "json" in ctype
    assert _json.loads(out) == {"ok": True, "error": None}
    assert seen == {"url": "https://github.com/cko-issuing/authorization/pull/5",
                    "method": merge.METHOD, "org": "cko-issuing"}


def test_route_post_rejects_foreign_host():
    state = {"html": "", "org": "o", "repo_map": {}, "squads": []}
    assert server._route_post("/merge", "evil.example.com", b"{}", state)[0] == 403


def test_route_post_unknown_path_404s():
    state = {"html": "", "org": "o", "repo_map": {}, "squads": []}
    assert server._route_post("/nope", "localhost", b"{}", state)[0] == 404


def test_route_post_merge_tolerates_bad_body(monkeypatch):
    monkeypatch.setattr(merge, "merge_pr", lambda url, method, org, head=None: {"ok": False, "error": "x"})
    state = {"html": "", "org": "o", "repo_map": {}, "squads": []}
    status, _c, out = server._route_post("/merge", "localhost", b"not json", state)
    assert status == 200 and _json.loads(out)["ok"] is False


def test_refresh_payload_includes_await_second_and_nudge(monkeypatch):
    import config
    me = config.GITHUB_LOGIN
    rowd = {"repo": "authorization", "title": "Bump x", "url": "https://gh/1", "type": "dependabot",
            "checks": "passing", "mergeable": "blocked", "approvals": 1, "required": 2,
            "approvers": [me], "team": "scheme", "created": "", "updated": ""}
    monkeypatch.setattr(prs, "list_for_repos", lambda *a: {"rows": [rowd], "error": None})
    monkeypatch.setattr(spacelift, "gather", lambda *a: {"drifts": {"rows": [], "error": None}})
    p = server.refresh_payload("o", {}, ["payments"], datetime(2026, 11, 2, 9, 0))
    assert "await_html" in p and "nudge_text" in p
    assert "authorization" in p["await_html"] and "https://gh/1" in p["nudge_text"]


def test_refresh_payload_carries_pr_error(monkeypatch):
    monkeypatch.setattr(prs, "list_for_repos", lambda *a: {"rows": [], "error": "PR gather failed: x"})
    monkeypatch.setattr(spacelift, "gather", lambda *a: {"drifts": {"rows": [], "error": None}})
    p = server.refresh_payload("o", {}, ["payments"], datetime(2026, 11, 2, 9, 0))
    assert "failed" in p["pr_error"]


def test_merge_only_goes_ahead_for_the_commit_that_was_confirmed(monkeypatch):
    seen = []
    monkeypatch.setattr(merge, "merge_pr", lambda url, method, org, head=None: seen.append(head) or
                        {"ok": True, "error": None, "queued": False})
    url = "https://github.com/cko-issuing/authorization/pull/5"
    state = {"html": "", "org": "cko-issuing", "repo_map": {}, "squads": [],
             "model": {"prs": {"rows": [{"url": url, "head": "b" * 40}]}}}
    stale = _json.loads(server._route_post("/merge", "localhost",
                                           _json.dumps({"url": url, "head": "c" * 40}).encode(), state)[2])
    missing = _json.loads(server._route_post("/merge", "localhost", _json.dumps({"url": url}).encode(), state)[2])
    assert stale["ok"] is False and missing["ok"] is False and seen == []  # never merged unpinned or stale
    server._route_post("/merge", "localhost", _json.dumps({"url": url, "head": "b" * 40}).encode(), state)
    assert seen == ["b" * 40]
