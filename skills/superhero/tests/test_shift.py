import json
import re
from datetime import datetime

import merge
import render
import server
import shift


def _state(model=None, kept=None):
    m = {"window": {"start": "2026-11-27T17:00:00+00:00", "end": "2026-12-03T09:00:00+00:00"}}
    m.update(model or {})
    return server.new_state(m, "cko-issuing", ["payments"], kept=kept)


def _post(state, path, body=None):
    status, _c, out = server._route_post(path, "localhost", json.dumps(body or {}).encode(), state)
    return json.loads(out)


ALERT = {"title": "Declines up", "channel": "c", "ts": "1793450400",
         "permalink": "https://x.slack.com/archives/C1/p1793450400000100"}
PR_BOT = {"repo": "risk-engine", "title": "Bump x", "url": "https://github.com/cko-issuing/risk-engine/pull/5",
          "type": "dependabot", "mergeable": "ready", "checks": "passing", "approvals": 2, "required": 2}


def test_results_are_kept_for_the_week_and_come_back_after_a_restart():
    st = _state()
    _post(st, "/jobs/run", {"job": "alerts"})
    st["board"].take(0)
    assert _post(st, "/jobs/result", {"job": "alerts", "payload": [ALERT]}) == {"ok": True}
    again = _state(kept=shift.load())
    assert again["model"]["alerts"]["rows"][0]["title"] == "Declines up"
    assert again["board"].snapshot()["alerts"]["status"] == "done"


def test_other_weeks_are_not_loaded_and_clear_forgets_only_this_week():
    old = datetime(2026, 11, 20, 12)
    shift.save("alerts", {"section": {"rows": [ALERT], "error": None}}, now=old)
    assert shift.load(now=datetime(2026, 12, 3, 12)) == {}
    shift.save("alerts", {"section": {"rows": [], "error": None}})
    assert shift.clear() == 1 and shift.load() == {}
    assert shift.load(now=old)  # a week you chose to keep stays
    assert shift.clear_all() == 1 and shift.load(now=old) == {}


def test_an_open_dashboard_keeps_writing_to_the_week_it_started_in(monkeypatch):
    monkeypatch.setattr(shift, "_PINNED", None)
    shift.pin(datetime(2026, 12, 4, 12))  # Friday of the week of 30 Nov
    monkeypatch.setattr(shift, "local_now", lambda: datetime(2026, 12, 7, 10))  # next Monday
    assert shift.week_key() == "2026-11-30"


def test_yes_please_queues_every_unchecked_slack_check():
    st = _state({"alerts": [ALERT]})
    _post(st, "/jobs/run", {"job": "slack"})
    assert sorted(j["job"] for j in st["board"].take(0)) == ["leftovers", "questions"]


def test_alfred_says_he_is_still_looking_then_briefs():
    view = server.view_model(_state())
    assert "still going through GitHub and Spacelift" in render.alfred_html(view)
    assert 'data-job="slack"' in render.alfred_html(view)  # he asks before touching Slack
    view.update(prs={"rows": [PR_BOT, dict(PR_BOT, url="u2", mergeable="blocked", checks="failing")],
                     "error": None},
                drifts={"rows": [{"stack": "s", "url": "d"}], "error": None}, await_second={"rows": []})
    html = render.alfred_html(view, now=datetime(2026, 12, 3, 9))
    assert "Good morning. 2 PRs are open:" in html
    assert "1 ready to merge" in html and "1 failing" in html and "1 drift</a> wants" in html


def test_alfred_sums_up_slack_once_checked():
    view = server.view_model(_state({"alerts": [ALERT], "questions": [], "leftovers": []}))
    html = render.alfred_html(view)
    assert "In Slack: " in html and "1 alert nobody has touched" in html and "no open questions" in html


def test_recap_marks_coverage_and_offers_to_clear():
    st = _state({"alerts": [ALERT, dict(ALERT, permalink="https://x.slack.com/archives/C1/p2")]})
    st["model"]["prs"] = {"rows": [PR_BOT], "error": None}
    html = render.alfred_html(server.view_model(st), now=datetime(2026, 12, 4, 10))  # a Friday
    assert "Shall I draft the recap?" in html and 'data-job="recap"' in html
    _post(st, "/jobs/run", {"job": "recap"})
    st["board"].take(0)
    out = _post(st, "/jobs/result", {"job": "recap", "payload": {
        "channel": "issuing-payments", "link": "https://x.slack.com/archives/C04QTJMP6J0",
        "items": [ALERT["permalink"] + "?thread_ts=1"]}})
    assert out == {"ok": True}
    state = server.state_payload(st)
    # bot PRs are a backlog count in the recap, not links, so they're outside the coverage check
    assert "1 of 2 open items are in it" in state["overview"]
    assert "Drafts &amp; Sent" in state["overview"] and 'href="https://x.slack.com/archives/C04QTJMP6J0"' in state["overview"]
    assert "Shall I clear what I kept" in state["overview"] and 'data-shift="clear"' in state["overview"]
    assert render.norm_url(ALERT["permalink"]) in state["recap_urls"]
    assert shift.load()["recap"]["channel"] == "issuing-payments"
    cleared = _post(st, "/shift/clear")
    assert "cleared what I kept" in cleared["overview"] and shift.load() == {}


def test_keep_it_stops_asking():
    st = _state()
    st["model"]["recap"] = {"channel": "c", "items": [], "kept": False}
    out = _post(st, "/shift/keep")
    assert "Shall I clear" not in out["overview"]


def test_recap_result_must_list_items():
    st = _state()
    assert _post(st, "/jobs/result", {"job": "recap", "payload": "drafted"})["ok"] is False


def test_open_items_cover_every_open_thing():
    model = {"alerts": {"rows": [ALERT]},
             "questions": {"rows": [{"text": "q", "permalink": "p1", "verdict": "answered"},
                                    {"text": "q2", "permalink": "p2", "verdict": "partial"}]},
             "leftovers": {"rows": [{"kind": "note", "text": "n"}]},
             "prs": {"rows": [PR_BOT, dict(PR_BOT, type="human", url="h")]},
             "drifts": {"rows": [{"stack": "s", "url": "d"}]}}
    model["alerts"]["rows"].append(dict(ALERT, title="Spacelift drift detection run was auto-discarded"))
    kinds = [i["kind"] for i in render.open_items(model)]
    # answered questions, human PRs and Spacelift's drift alerts are not handed over;
    # drifts come from the Drifts section
    assert kinds == ["alert", "question", "note", "pr", "drift"]


def test_spacelift_drift_alerts_leave_the_alerts_section():
    st = server.new_state({"window": {"start": "2026-11-27T17:00:00+00:00", "end": "2026-12-03T09:00:00+00:00"}},
                          "cko-issuing", ["payments"])
    st["board"].request("alerts")
    st["board"].take(0)
    drift = dict(ALERT, title="*:warning: A Spacelift drift detection run was auto-discarded :warning:*",
                 permalink="http://s/drift")
    server._job_result(st, {"job": "alerts", "payload": [ALERT, drift]})
    assert [r["permalink"] for r in st["model"]["alerts"]["rows"]] == [ALERT["permalink"]]


def test_merge_drops_the_row_so_counts_follow(monkeypatch):
    monkeypatch.setattr(merge, "merge_pr", lambda url, method, org, head=None: {"ok": True, "error": None})
    st = _state()
    st["model"]["prs"] = {"rows": [dict(PR_BOT, head="a" * 40)], "error": None}
    _post(st, "/merge", {"url": PR_BOT["url"], "head": "a" * 40})
    assert st["model"]["prs"]["rows"] == []


def test_rerun_only_accepts_actions_runs_under_the_org():
    calls = []
    out = merge.rerun_failed(["https://github.com/cko-issuing/r/actions/runs/11/job/1",
                              "https://github.com/cko-issuing/r/actions/runs/11/job/2",
                              "https://github.com/evil/r/actions/runs/9", "https://ci.example/1"],
                             org="cko-issuing", run=lambda cmd, **k: calls.append(cmd))
    assert out["ok"] and calls == [["gh", "run", "rerun", "11", "--failed", "-R", "cko-issuing/r"]]
    assert merge.rerun_failed(["https://ci.example/1"], org="cko-issuing")["ok"] is False


def test_page_has_merge_all_and_failing_links():
    html = render.render_dashboard({**server.view_model(_state()), "prs": {"rows": [PR_BOT], "error": None}})
    assert 'id="pr-merge-all"' in html and "function checksCell" in html and 'id="alfred"' in html


def test_drift_row_shows_the_plan():
    html = render.drifts_body([{"stack": "s", "url": "u", "state": "UNCONFIRMED", "since": "",
                                "delta": {"add": 1, "change": 0, "delete": 1}}])
    assert "+1" in html and "~0" in html and "−1" in html and "to destroy" in html


Q_CMS = {"verdict": "unanswered", "text": "CMS card limits?", "channel": "ask-issuing", "ts": "1",
         "permalink": "https://x.slack.com/archives/C2/p1"}
Q_OURS = dict(Q_CMS, text="Why declined?", permalink="https://x.slack.com/archives/C2/p2")


def test_not_ours_hides_a_question_for_good_and_keeps_it_out_of_the_recap():
    st = _state({"questions": [Q_CMS, Q_OURS]})
    out = _post(st, "/questions/exclude", {"url": Q_CMS["permalink"]})
    assert "CMS card limits?" in out["sections"]["questions"]  # listed under "Not ours", with Bring back
    assert 'data-restore="' + Q_CMS["permalink"] in out["sections"]["questions"]
    assert [r["text"] for r in st["model"]["questions"]["rows"]] == ["Why declined?"]
    assert all(i["url"] != Q_CMS["permalink"] for i in render.open_items(st["model"]))
    _s, _c, body = server._route("/recap/items", "localhost", st)
    assert json.loads(body)["not_ours"] == [Q_CMS["permalink"]]
    # a re-check that finds it again does not bring it back
    _post(st, "/jobs/run", {"job": "questions"}); st["board"].take(0)
    _post(st, "/jobs/result", {"job": "questions", "payload": [Q_CMS, Q_OURS]})
    assert [r["text"] for r in st["model"]["questions"]["rows"]] == ["Why declined?"]
    # nor does a restart
    again = _state(kept=shift.load())
    assert [r["text"] for r in again["model"]["questions"]["rows"]] == ["Why declined?"]


def test_bring_back_restores_the_question():
    st = _state({"questions": [Q_CMS]})
    _post(st, "/questions/exclude", {"url": Q_CMS["permalink"]})
    _post(st, "/questions/restore", {"url": Q_CMS["permalink"]})
    assert st["model"]["questions"]["rows"][0]["text"] == "CMS card limits?"
    assert st["model"]["questions_excluded"] == []


def test_question_rows_carry_a_not_ours_button_when_served():
    html = render.job_section_html("questions", server.view_model(_state({"questions": [Q_OURS]})))
    assert 'data-exclude="' + Q_OURS["permalink"] in html and ">Not ours</button>" in html


L_DRIFT = {"kind": "drift", "text": "Drift on x", "url": "https://cko-issuing.app.spacelift.io/stack/x/run/1"}
L_NOTE = {"kind": "note", "text": "Cino presentments  (Gulshan)"}


def test_done_leftover_leaves_the_list_and_the_recap_and_is_kept():
    st = _state({"leftovers": [L_DRIFT, L_NOTE]})
    html = render.job_section_html("leftovers", server.view_model(st))
    assert 'data-done="note:Cino presentments (Gulshan)"' in html and ">Done</button>" in html
    out = _post(st, "/leftovers/done", {"key": render.leftover_key(L_NOTE)})
    assert "1 marked done" in out["sections"]["leftovers"] and "data-undone=" in out["sections"]["leftovers"]
    assert [r["text"] for r in st["model"]["leftovers"]["rows"]] == ["Drift on x"]
    assert all(i["text"] != L_NOTE["text"] for i in render.open_items(st["model"]))
    _s, _c, body = server._route("/recap/items", "localhost", st)
    assert json.loads(body)["done"] == [L_NOTE["text"]]
    # a re-check finds it again: still done
    _post(st, "/jobs/run", {"job": "leftovers"}); st["board"].take(0)
    _post(st, "/jobs/result", {"job": "leftovers", "payload": [L_DRIFT, L_NOTE]})
    assert len(st["model"]["leftovers"]["rows"]) == 1
    # and after a restart, from the week's cache
    again = _state(kept=shift.load())
    assert [r["text"] for r in again["model"]["leftovers"]["rows"]] == ["Drift on x"]
    assert again["model"]["leftovers_done"] == [L_NOTE]


def test_bring_back_undoes_a_done_leftover():
    st = _state({"leftovers": [L_DRIFT]})
    _post(st, "/leftovers/done", {"key": render.leftover_key(L_DRIFT)})
    _post(st, "/leftovers/restore", {"key": render.leftover_key(L_DRIFT)})
    assert st["model"]["leftovers"]["rows"] == [L_DRIFT] and st["model"]["leftovers_done"] == []
    assert shift.load()["done_leftovers"] == []


def test_recap_waits_until_late_in_the_week():
    assert not render.recap_time(datetime(2026, 11, 30, 10))   # Monday morning
    assert not render.recap_time(datetime(2026, 12, 3, 11))    # Thursday before noon
    assert render.recap_time(datetime(2026, 12, 3, 14))        # Thursday afternoon
    assert render.recap_time(datetime(2026, 12, 7, 8))         # Monday before 09:00, week not over
    view = server.view_model(_state())
    assert "Shall I draft the recap" not in render.alfred_html(view, now=datetime(2026, 11, 30, 10))
    assert "nearly the end of the week. Shall I draft the recap?" in render.alfred_html(view, now=datetime(2026, 12, 4, 10))


def test_folding_signature_follows_what_alfred_says_not_the_numbers():
    st = _state()
    st["model"]["prs"] = {"rows": [PR_BOT], "error": None}
    now = datetime(2026, 11, 30, 10)
    sig = lambda: re.search(r'data-sig="([^"]+)"', render.alfred_html(server.view_model(st), now=now)).group(1)
    first = sig()
    st["model"]["prs"]["rows"].append(dict(PR_BOT, url="u2"))
    assert sig() == first                      # more PRs: he stays folded
    _post(st, "/jobs/run", {"job": "alerts"})
    assert sig() != first                      # Slack work started: he speaks up again
    html = render.alfred_html(server.view_model(st), now=now)
    assert 'data-alfred="fold"' in html and 'data-alfred="unfold"' in html


def test_marks_are_readable_without_the_dashboard():
    st = _state({"questions": [Q_CMS], "leftovers": [L_NOTE]})
    _post(st, "/questions/exclude", {"url": Q_CMS["permalink"]})
    _post(st, "/leftovers/done", {"key": render.leftover_key(L_NOTE)})
    assert shift.marks() == {"not_ours": [Q_CMS["permalink"]], "done": [L_NOTE["text"]]}


def test_a_done_group_stays_done_when_regrouped_but_new_members_show():
    g = {"kind": "alert", "text": "Visa: 2 untouched", "url": "https://s/a1",
         "links": [{"url": "https://s/a1", "label": "x"}, {"url": "https://s/a2", "label": "y"}]}
    st = _state({"leftovers": [g]})
    _post(st, "/leftovers/done", {"key": render.leftover_key(g)})
    assert shift.marks()["done"] == ["https://s/a1", "https://s/a2"]
    smaller = dict(g, text="Visa: 1 untouched", url="https://s/a2", links=[{"url": "https://s/a2", "label": "y"}])
    grown = dict(g, text="Visa: 2 untouched", url="https://s/a3",
                 links=[{"url": "https://s/a2", "label": "y"}, {"url": "https://s/a3", "label": "z"}])
    _post(st, "/jobs/run", {"job": "leftovers"}); st["board"].take(0)
    _post(st, "/jobs/result", {"job": "leftovers", "payload": [smaller, grown]})
    assert [r["text"] for r in st["model"]["leftovers"]["rows"]] == ["Visa: 2 untouched"]
