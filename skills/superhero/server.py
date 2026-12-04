"""Local dashboard server.

Starts instantly: the page is served before any gh / spacectl / Claude work.

* Live sections (PRs, 2nd review, drifts) are gathered in a background thread at
  startup; the page asks /refresh for them as soon as it opens and again on the
  Refresh button (zero Claude tokens).
* Claude sections (alerts, questions, leftovers, the Slack half of metrics) are
  jobs: a button on the page queues one (/jobs/run), the Claude session waiting
  on `python3 jobs.py wait` does it and posts the result (/jobs/result), and the
  page polls /state to fill the section in.
"""

import hmac
import json
import os
import secrets
import threading
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import config
import headless
import jobs
import merge
import metrics
import prs
import render
import second_review
import settings
import shift
import spacelift
from window import compute_window, local_now

SECTION_JOBS = ("alerts", "questions", "leftovers")
# Requests that mean a person is using the page (they keep the server alive).
# Polling and the waiting Claude session do not.
_USER_PATHS = ("/", "/refresh", "/merge", "/rerun", "/jobs/run", "/jobs/result", "/login/spacelift",
               "/shift/clear", "/shift/keep", "/questions/exclude", "/questions/restore",
               "/leftovers/done", "/leftovers/restore")


def drift_payload(squads: list[str]) -> dict:
    """The Drifts section on its own (spacectl only), as the fields the page applies."""
    dr = spacelift.gather(squads)["drifts"]
    return {
        "drifts_html": render.drifts_body(dr["rows"], dr.get("unchecked")),
        "drifts_error": dr["error"],
        "drift_chip": render.drift_chip(dr["rows"]),
        "n_drifts": len(dr["rows"]),
        "drift_rows": dr["rows"],
        "drift_unchecked": dr.get("unchecked", []),
    }


def run_spacelift_login(state: dict) -> None:
    """Background half of the Sign in button: run the browser sign-in, then pull
    Drifts again so the page can drop the banner without a full Refresh."""
    box = state["login"]
    result = spacelift.login()
    if result["ok"]:
        drifts = drift_payload(state["squads"])
        if "model" in state:
            state["model"]["drifts"] = {"rows": drifts["drift_rows"], "error": drifts["drifts_error"],
                                        "unchecked": drifts.get("drift_unchecked", [])}
        box.update(status="ok", error=None, drifts=drifts)
    else:
        box.update(status="error", error=result["error"])


def _start_login(state: dict) -> dict:
    box = state.setdefault("login", {"status": "idle"})
    if box.get("status") != "running":
        box.clear()
        box.update(status="running", error=None)
        threading.Thread(target=run_spacelift_login, args=(state,), daemon=True).start()
    return {"status": box["status"]}


def refresh_payload(org: str, repo_map: dict, squads: list[str], now: datetime) -> dict:
    """Assemble the zero-Claude-token refresh data: PRs for the cached repo map
    and the Terraform drifts section, as HTML fragments (from render.py, the single
    source of markup) plus the PR rows and a scoped time stamp."""
    pr = prs.list_for_repos(org, repo_map)
    dr = spacelift.gather(squads)["drifts"]
    awaiting = second_review.awaiting_second_review(pr["rows"], config.GITHUB_LOGIN)
    return {
        "pr_rows": pr["rows"],
        "pr_controls_html": render.pr_controls_html(pr["rows"]),
        "pr_error": pr["error"],
        "drifts_html": render.drifts_body(dr["rows"], dr.get("unchecked")),
        "drifts_error": dr["error"],
        "drift_chip": render.drift_chip(dr["rows"]),
        "n_drifts": len(dr["rows"]),
        "drift_rows": dr["rows"],
        "drift_unchecked": dr.get("unchecked", []),
        "await_html": render.second_review_body(awaiting),
        "await_chip": render.await_chip(awaiting),
        "n_await": len(awaiting),
        "await_rows": awaiting,
        "nudge_text": second_review.nudge_text(awaiting),
        "await_has_rows": bool(awaiting),
        "stamp": now.strftime("%H:%M"),
    }


def _parse_iso(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def _excluded_urls(model: dict) -> set:
    return {render.norm_url(r.get("permalink")) for r in model.get("questions_excluded") or []}


def _apply_exclusions(model: dict) -> None:
    """Questions marked "not ours" never come back, not even on a re-check.
    Spacelift's drift alerts leave the Alerts section: the Drifts section
    already covers them, straight from Spacelift."""
    alerts = model.get("alerts")
    if alerts and alerts.get("rows"):
        alerts["rows"] = [r for r in alerts["rows"] if not render.is_spacelift_drift(r)]
    # a Done leftover stays done when a re-check regroups it (its first link
    # gone, its count changed); a group with a new member alert shows again
    done = set().union(*(render.leftover_keys(r) for r in model.get("leftovers_done") or []))
    lefts = model.get("leftovers")
    if lefts and done:
        lefts["rows"] = [r for r in lefts.get("rows", []) if not render.leftover_keys(r) <= done]
    section, gone = model.get("questions"), _excluded_urls(model)
    if section and gone:
        section["rows"] = [r for r in section.get("rows", [])
                           if render.norm_url(r.get("permalink")) not in gone]


def _save_questions(state: dict) -> None:
    model = state["model"]
    shift.save("excluded_questions", model.get("questions_excluded") or [])
    if model.get("questions") is not None:
        shift.save("questions", {"section": model["questions"],
                                 "checked_at": datetime.now().isoformat(timespec="seconds")})


def _exclude_question(state: dict, url: str) -> dict:
    model = state["model"]
    key = render.norm_url(url)
    rows = (model.get("questions") or {}).get("rows", [])
    hit = [r for r in rows if render.norm_url(r.get("permalink")) == key]
    if hit and key not in _excluded_urls(model):
        model.setdefault("questions_excluded", []).extend(hit[:1])
        _apply_exclusions(model)
        _save_questions(state)
    return state_payload(state)


def _restore_question(state: dict, url: str) -> dict:
    model = state["model"]
    key = render.norm_url(url)
    back = [r for r in model.get("questions_excluded") or [] if render.norm_url(r.get("permalink")) == key]
    if back:
        model["questions_excluded"] = [r for r in model["questions_excluded"] if r not in back]
        if model.get("questions") is not None:
            model["questions"]["rows"] = list(model["questions"].get("rows", [])) + back
        _save_questions(state)
    return state_payload(state)


def _save_leftovers(state: dict) -> None:
    model = state["model"]
    shift.save("done_leftovers", model.get("leftovers_done") or [])
    if model.get("leftovers") is not None:
        shift.save("leftovers", {"section": model["leftovers"],
                                 "checked_at": datetime.now().isoformat(timespec="seconds")})


def _done_leftover(state: dict, key: str) -> dict:
    """The superhero dealt with a leftover: it leaves the list and the recap,
    and stays done for the rest of the week (even on a re-check)."""
    model = state["model"]
    rows = (model.get("leftovers") or {}).get("rows", [])
    hit = [r for r in rows if render.leftover_key(r) == key]
    if hit:
        model.setdefault("leftovers_done", []).extend(hit[:1])
        _apply_exclusions(model)
        _save_leftovers(state)
    return state_payload(state)


def _undone_leftover(state: dict, key: str) -> dict:
    model = state["model"]
    back = [r for r in model.get("leftovers_done") or [] if render.leftover_key(r) == key]
    if back:
        model["leftovers_done"] = [r for r in model["leftovers_done"] if r not in back]
        if model.get("leftovers") is not None:
            model["leftovers"]["rows"] = list(model["leftovers"].get("rows", [])) + back
        _save_leftovers(state)
    return state_payload(state)


def new_state(model: dict, org: str, squads: list[str], kept: dict | None = None) -> dict:
    """Server state for a live dashboard. `model` may already hold Claude-judged
    sections (a full up-front run); then what was kept for this superhero week
    (see shift.py) fills the rest; anything still missing starts unchecked."""
    board = jobs.Board()
    for key in SECTION_JOBS:
        if key in model:
            model[key] = jobs.normalise_section(model[key])
            board.finish(key)
        elif kept and isinstance(kept.get(key), dict) and "section" in kept[key]:
            model[key] = jobs.normalise_section(kept[key]["section"])
            board.finish(key, now=_parse_iso(kept[key].get("checked_at")))
    if kept and isinstance(kept.get("excluded_questions"), list):
        model["questions_excluded"] = kept["excluded_questions"]
    if kept and isinstance(kept.get("done_leftovers"), list):
        model["leftovers_done"] = kept["done_leftovers"]
    _apply_exclusions(model)
    if kept and isinstance(kept.get("recap"), dict):
        model["recap"] = kept["recap"]
        board.finish("recap", now=_parse_iso(kept["recap"].get("at")))
    return {"model": model, "org": org, "repo_map": {}, "squads": squads, "board": board,
            "metrics": {}, "warm": threading.Event(), "live_lock": threading.Lock(),
            "first_refresh": True, "costs": headless.load_costs()}


def _store_live(state: dict, payload: dict) -> None:
    """Keep the latest live sections in the model so a page reload renders them."""
    state["model"].update(
        prs={"rows": payload["pr_rows"], "error": payload["pr_error"]},
        drifts={"rows": payload.get("drift_rows", []), "error": payload["drifts_error"],
                "unchecked": payload.get("drift_unchecked", [])},
        await_second={"rows": payload.get("await_rows", [])},
        live_stamp=payload["stamp"],
    )


def warm(state: dict) -> None:
    """Startup gather, off the request path: resolve the owned repos once, then
    pull PRs and drifts. /refresh waits on this instead of repeating it."""
    try:
        payload = _discover_and_gather(state)
    except (Exception, SystemExit) as e:  # surface any failure (gh exits) as a banner, never a dead page
        try:  # GitHub is down, but Spacelift may not be: Drifts reports for itself
            drifts = drift_payload(state["squads"])
        except Exception as de:  # noqa: BLE001
            drifts = {"drifts_html": "", "drifts_error": f"Spacelift check failed: {de}", "drift_chip": "",
                      "n_drifts": 0, "drift_rows": [], "drift_unchecked": []}
        payload = {"pr_rows": [], "pr_controls_html": render.pr_controls_html([]),
                   "pr_error": prs._pr_error(e), **drifts, "await_html":
                   render.second_review_body([]), "await_chip": "", "n_await": 0,
                   "nudge_text": "", "await_has_rows": False,
                   "stamp": datetime.now().strftime("%H:%M")}
    state["warm_payload"] = payload
    _store_live(state, payload)
    state["warm"].set()


def _discover(state: dict) -> str | None:
    """Resolve the owned repos into state. A partial answer is used for the
    page (with a note) but marked, so Refresh tries again and metrics won't
    count against it. Returns the note, or None."""
    try:
        state["repo_map"] = prs.owned_repos(state["org"], config.TEAM_SLUGS)
        state["ownership_incomplete"] = False
        return None
    except prs.IncompleteOwnership as e:
        state["repo_map"], state["ownership_incomplete"] = e.owned, True
        return f"Some repos may be missing: {e}. Hit Refresh to check again."


def _discover_and_gather(state: dict) -> dict:
    note = _discover(state)
    payload = refresh_payload(state["org"], state["repo_map"], state["squads"], datetime.now())
    if note:
        payload["pr_error"] = (payload.get("pr_error") + " · " if payload.get("pr_error") else "") + note
    return payload


def _refresh(state: dict, initial: bool = False) -> dict:
    if "warm" not in state:  # bare state (tests, legacy): gather directly
        return refresh_payload(state["org"], state["repo_map"], state["squads"], datetime.now())
    state["warm"].wait()
    with state["live_lock"]:
        if initial and state["first_refresh"]:  # the page's own first load: the startup gather answers it
            state["first_refresh"] = False
            return state["warm_payload"]
        state["first_refresh"] = False  # a Refresh click always gathers again
        if not state["repo_map"] or state.get("ownership_incomplete"):
            # the startup sweep failed or was partial (signed out? a blip?): try again
            try:
                payload = _discover_and_gather(state)
            except (Exception, SystemExit) as e:  # show it, as the startup gather does
                return {**state["warm_payload"], "pr_error": prs._pr_error(e)}
        else:
            payload = refresh_payload(state["org"], state["repo_map"], state["squads"], datetime.now())
        _store_live(state, payload)
        return payload


def view_model(state: dict) -> dict:
    """The model as the renderer wants it: sections plus job and listener state."""
    board = state["board"]
    return {**state["model"], "served": True, "jobs": board.snapshot(),
            "listening": board.listening(), "metrics": state["metrics"],
            "token": state.get("token"), "costs": state.get("costs") or {},
            "background": "runner" in state}


def state_payload(state: dict) -> dict:
    """What the page polls: current markup of every Claude-backed part."""
    view = view_model(state)
    pr_running = (state["metrics"].get("prs") or {}).get("status") == "running"
    return {
        "overview": render.alfred_html(view),
        "recap_urls": render.recap_urls(view),
        "sections": {k: render.job_section_html(k, view) for k in SECTION_JOBS},
        "nav": {k: v for k, v in render.nav_counts(view).items() if k in SECTION_JOBS},
        "metrics_html": render.metrics_body(view),
        "active": state["board"].active() or pr_running,
    }


def run_pr_metrics(state: dict, months_n: int, run_id: int, today: date | None = None) -> None:
    """The scripted half of metrics: bot PRs per month via gh, one month at a
    time so the page can show progress. Stops quietly if cancelled or superseded."""
    m = state["metrics"]
    first, last = metrics.last_full_months(months_n, today or date.today())
    months = metrics.month_ranges(first, last)
    box = {"status": "running", "done": 0, "total": len(months), "data": {}, "error": None,
           "note": None}
    m["prs"] = box

    def notify(err):  # GitHub pushed back (or let a search through again)
        if not err:
            box["note"] = None
        elif "rate limit" in err.lower():
            box["note"] = "GitHub is rate limiting, retrying"
        else:
            box["note"] = "GitHub search failed, retrying"

    def search(extra, org):
        return metrics._gh_search(extra, org, notify=notify)

    try:
        cached = metrics.load_pr_cache()
        if not all(month[0] in cached for month in months):
            state["warm"].wait()  # the owned-repo list is only needed for months not yet counted
        repos = set(state["repo_map"])
        if (not repos or state.get("ownership_incomplete")) and not all(month[0] in cached for month in months):
            # counting against an unknown repo list would cache false zeros for good
            box.update(status="error", error="The team's repos couldn't be listed: hit Refresh, then load again")
            return
        for month in months:
            if m.get("run_id") != run_id:
                return
            box["data"].update(metrics.pr_metrics_cached([month], repos, state["org"], search,
                                                         today=today))
            box["done"] += 1
        box["status"] = "done"
    except (Exception, SystemExit) as e:  # _gh_search raises SystemExit on failure
        box.update(status="error", error=prs._pr_error(e) if prs.is_auth_error(str(e)) else str(e))


def _run_job(state: dict, body: dict) -> None:
    job = body.get("job", "")
    if job == "metrics":
        try:
            months_n = max(1, min(24, int(body.get("months") or 6)))
        except (TypeError, ValueError):
            months_n = 6
        if not state["board"].request(job, {"months": months_n}):
            return
        m = state["metrics"]
        m.update(months=months_n, run_id=m.get("run_id", 0) + 1, slack={})
        threading.Thread(target=run_pr_metrics, args=(state, months_n, m["run_id"]),
                         daemon=True).start()
    elif job == "slack":  # Alfred's "yes, go through Slack": whatever is not checked yet, else all three
        todo = [k for k in SECTION_JOBS if state["model"].get(k) is None] or list(SECTION_JOBS)
        for key in todo:
            state["board"].request(key)
    else:
        state["board"].request(job)


def _cancel_job(state: dict, body: dict) -> None:
    job = body.get("job", "")
    state["board"].cancel(job)
    if "runner" in state:
        state["runner"].cancel(job)
    if job == "metrics":
        m = state["metrics"]
        m["run_id"] = m.get("run_id", 0) + 1  # stops the PR thread at its next month
        if (m.get("prs") or {}).get("status") == "running":
            m["prs"]["status"] = "done" if m["prs"]["data"] else "cancelled"
            if not m["prs"]["data"]:
                m.pop("prs")


def _job_result(state: dict, body: dict) -> dict:
    job, error, payload = body.get("job", ""), body.get("error"), body.get("payload")
    if job not in jobs.JOBS:
        return {"ok": False, "error": f"unknown job {job!r}"}
    if not error:
        if job == "metrics":
            if not isinstance(payload, dict) or "slack" not in payload:
                return {"ok": False, "error": "metrics result must be the JSON report from "
                                              "`metrics.py slack --out <file>`"}
            state["metrics"]["slack"] = payload
        elif job == "recap":
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                return {"ok": False, "error": 'recap result must be {"channel": ..., "items": [urls in the '
                                              'leftovers list]}'}
            recap = {"channel": str(payload.get("channel") or config.RECAP_CHANNEL),
                     "link": str(payload.get("link") or ""),
                     "items": [str(u) for u in payload["items"] if u],
                     "at": datetime.now().isoformat(timespec="seconds"), "kept": False}
            state["model"]["recap"] = recap
            shift.save("recap", recap)
        else:
            section = jobs.normalise_section(payload)
            state["model"][job] = section
            _apply_exclusions(state["model"])
            shift.save(job, {"section": section, "checked_at": datetime.now().isoformat(timespec="seconds")})
    state["board"].finish(job, error=error)
    return {"ok": True}


def post_background(state: dict, job: str, payload=None, error: str | None = None,
                    cost: float | None = None) -> None:
    """A background run's result, posted as `jobs.py done/fail` would. A result
    the server rejects still ends the job (as a failure), never leaves it running."""
    if cost is not None:
        state.setdefault("costs", {})[job] = {"usd": round(cost, 2),
                                              "at": datetime.now().isoformat(timespec="seconds")}
    out = _job_result(state, {"job": job, "payload": payload, "error": error})
    if not out.get("ok") and job in jobs.JOBS:
        state["board"].finish(job, error=out.get("error") or "the result was rejected")


def start_background(state: dict, bg: dict | None = None) -> bool:
    """Run the Slack jobs with `claude -p` when the settings ask for it."""
    bg = bg or settings.load()["background"]
    if not bg.get("enabled") or "board" not in state:
        return False
    runner = headless.Runner(state, lambda job, **kw: post_background(state, job, **kw), bg=bg)
    state["runner"] = runner
    runner.start()
    return True


def _shown_head(state: dict, url: str) -> str | None:
    """The head commit of the PR as last gathered (what the page shows). Taken
    from the server's own data, never from the request."""
    for r in ((state.get("model") or {}).get("prs") or {}).get("rows") or []:
        if r.get("url") == url:
            return r.get("head") or None
    return None


def _drop_merged(state: dict, url: str) -> None:
    """A merged PR leaves the model, so Alfred's counts and a reload agree."""
    prs_model = (state.get("model") or {}).get("prs")
    if prs_model and prs_model.get("rows"):
        prs_model["rows"] = [r for r in prs_model["rows"] if r.get("url") != url]


def _clear_shift(state: dict) -> dict:
    shift.clear()
    recap = (state.get("model") or {}).get("recap")
    if recap:
        recap["cleared"] = True
    return state_payload(state) if "board" in state else {"ok": True}


def _keep_shift(state: dict) -> dict:
    recap = (state.get("model") or {}).get("recap")
    if recap:
        recap["kept"] = True
        shift.save("recap", recap)
    return state_payload(state) if "board" in state else {"ok": True}


def _json(obj) -> tuple:
    return 200, "application/json", json.dumps(obj).encode("utf-8")


def _local(host: str) -> bool:
    return host.split(":")[0] in ("localhost", "127.0.0.1")


# Requests that act (every POST) or hand out work (/jobs/next) must carry the
# instance token. The Host check alone stops DNS rebinding, not another site's
# page posting to localhost; a custom header can't be sent cross-site without a
# CORS preflight, which this server never grants.
_GUARDED_GETS = ("/jobs/next",)


def _authorized(method: str, path: str, headers, state: dict) -> bool:
    token = state.get("token")
    if not token:
        return True  # a bare state (tests, the static page) has nothing to guard
    p = path.split("?")[0]
    if method == "GET" and p not in _GUARDED_GETS:
        return True
    origin = headers.get("Origin")
    if origin and _local(urlparse(origin).netloc) is False:
        return False
    return hmac.compare_digest(headers.get("X-Superhero-Token", ""), token)


def _route(path: str, host: str, state: dict):
    """Pure request routing → (status, content_type, body_bytes)."""
    if not _local(host):
        return 403, "text/plain", b"forbidden"
    url = urlparse(path)
    if url.path == "/":
        html = render.render_dashboard(view_model(state)) if "model" in state else state["html"]
        return 200, "text/html; charset=utf-8", html.encode("utf-8")
    if url.path == "/refresh":
        payload = _refresh(state, initial=parse_qs(url.query).get("initial") == ["1"])
        if "board" in state:
            payload = {**payload, "overview_html": render.alfred_html(view_model(state))}
        return _json(payload)
    if url.path == "/ping":
        return _json({"ok": True})
    if url.path == "/login/spacelift":
        return _json(state.get("login") or {"status": "idle"})
    if "board" in state:
        if url.path == "/state":
            return _json(state_payload(state))
        if url.path == "/recap/items":
            return _json({"items": render.open_items(state["model"]),
                          "not_ours": [r.get("permalink") for r in state["model"].get("questions_excluded") or []],
                          "done": shift.done_refs(state["model"].get("leftovers_done") or [])})
        if url.path == "/jobs/next":
            try:
                wait = min(60.0, float(parse_qs(url.query).get("wait", ["25"])[0]))
            except ValueError:
                wait = 25.0
            return _json({"jobs": state["board"].take(wait)})
    return 404, "text/plain", b"not found"


def _route_post(path: str, host: str, body: bytes, state: dict):
    """Pure routing for POST requests → (status, content_type, body_bytes).

    /merge squash-merges one PR via the gh CLI. merge.py re-validates the URL
    against the active org before shelling out, so a stray or crafted request
    can't run gh on an arbitrary target. /jobs/* drive the Claude job board."""
    if not _local(host):
        return 403, "text/plain", b"forbidden"
    try:
        data = json.loads(body or b"{}") or {}
        if not isinstance(data, dict):
            data = {}
    except (ValueError, TypeError):
        data = {}
    p = path.split("?")[0]
    if p == "/merge":
        url = data.get("url", "")
        head = _shown_head(state, url)
        if not head or str(data.get("head") or "") != head:
            # the PR changed (or vanished) since it was confirmed: never merge unpinned
            return _json({"ok": False, "error": "This PR changed since you confirmed it. Refresh and check it again."})
        out = merge.merge_pr(url, merge.METHOD, state["org"], head=head)
        if out.get("ok") and not out.get("queued"):
            _drop_merged(state, data.get("url", ""))
        return _json(out)
    if p == "/rerun":
        urls = data.get("urls") if isinstance(data.get("urls"), list) else []
        return _json(merge.rerun_failed(urls, state["org"]))
    if p == "/login/spacelift":
        return _json(_start_login(state))
    if p == "/shutdown" and callable(state.get("shutdown")):
        threading.Thread(target=state["shutdown"], daemon=True).start()
        return _json({"ok": True})
    if "board" in state:
        if p == "/jobs/run":
            _run_job(state, data)
            return _json(state_payload(state))
        if p == "/jobs/cancel":
            _cancel_job(state, data)
            return _json(state_payload(state))
        if p == "/jobs/result":
            return _json(_job_result(state, data))
        if p == "/questions/exclude":
            return _json(_exclude_question(state, str(data.get("url", ""))))
        if p == "/questions/restore":
            return _json(_restore_question(state, str(data.get("url", ""))))
        if p == "/leftovers/done":
            return _json(_done_leftover(state, str(data.get("key", ""))))
        if p == "/leftovers/restore":
            return _json(_undone_leftover(state, str(data.get("key", ""))))
        if p == "/shift/clear":
            return _json(_clear_shift(state))
        if p == "/shift/keep":
            return _json(_keep_shift(state))
    return 404, "text/plain", b"not found"


def serve(state: dict, idle_minutes: int = 120, port: int = jobs.PORT, open_browser: bool = True) -> None:
    state.setdefault("token", secrets.token_urlsafe(24))
    """Serve the dashboard on a local port until idle. Blocks until shutdown."""
    idle = {"timer": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _respond(self, status, ctype, body):
            try:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                # never inside another site's frame (a disguised click would carry the token)
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the page or the waiter went away mid-response
            if self.path.split("?")[0] in _USER_PATHS:
                _bump()

        def do_GET(self):
            if _authorized("GET", self.path, self.headers, state):
                self._respond(*_route(self.path, self.headers.get("Host", ""), state))
            else:
                self._respond(403, "text/plain", b"forbidden")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0) or 0)
            raw = self.rfile.read(length) if length else b""
            if _authorized("POST", self.path, self.headers, state):
                self._respond(*_route_post(self.path, self.headers.get("Host", ""), raw, state))
            else:
                self._respond(403, "text/plain", b"forbidden")

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as err:
        raise SystemExit(f"can't listen on port {port}: {err} (is another program using it?)") from err
    httpd.daemon_threads = True

    def _bump():
        if idle["timer"]:
            idle["timer"].cancel()
        idle["timer"] = threading.Timer(idle_minutes * 60, httpd.shutdown)
        idle["timer"].daemon = True
        idle["timer"].start()

    url = f"http://localhost:{httpd.server_address[1]}/"
    state["shutdown"] = httpd.shutdown
    jobs.write_port_file(url, os.getpid(), state["token"])
    print(url, flush=True)
    _bump()
    if start_background(state):
        print("background Slack jobs: on (claude -p)", flush=True)
    if "warm" in state:
        threading.Thread(target=warm, args=(state,), daemon=True).start()
    if open_browser and not os.environ.get("SUPERHERO_NO_BROWSER"):
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    finally:
        if "runner" in state:
            state["runner"].stopped.set()
            for job in list(state["runner"].procs):
                state["runner"].cancel(job)
        if idle["timer"]:
            idle["timer"].cancel()
        httpd.server_close()
        try:
            os.remove(jobs.port_file())
        except OSError:
            pass  # already gone: nothing to tidy up


if __name__ == "__main__":
    import sys

    # Only `superhero start` launches the server (it passes --serve), so there is
    # one way in and one address.
    if "--serve" not in sys.argv[1:]:
        print("Start the dashboard with: superhero start", file=sys.stderr)
        sys.exit(2)
    if jobs.alive():
        print(jobs.server_url() + "/", "(already running)", flush=True)
        sys.exit(0)

    s, fresh, e = compute_window(local_now())
    model = {"window": {"start": s.isoformat(), "end": e.isoformat(), "fresh_start": fresh.isoformat()}}
    shift.pin()  # this dashboard belongs to the week it started in
    serve(new_state(model, config.ORG, config.SPACELIFT_SQUADS, kept=shift.load()))
