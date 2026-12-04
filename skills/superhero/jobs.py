"""On-demand Claude work for the dashboard: a small job board plus its CLI.

The page opens without any Claude work. Each Claude-backed section (alerts,
questions, leftovers, and the Slack half of metrics) has a button that queues a
job here. The Claude Code session that started the dashboard waits on the board,
does the job, and posts the result back; the page polls and fills the section in.

    python3 jobs.py wait                      # blocks until a button is clicked,
                                              # prints one job per line, exits
    python3 jobs.py done alerts rows.json     # post a job's result
    python3 jobs.py fail alerts "why"         # post a failure instead
    python3 jobs.py url                       # where the dashboard is served
    python3 jobs.py open-items                # what the page shows as still open
                                              # (the recap job starts from these)
"""

import json
import os
import sys
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime


JOBS = ("alerts", "questions", "leftovers", "metrics", "recap")
ACTIVE = ("queued", "running")
# How long after the last sign of a waiting session a queued job is still
# considered "about to be picked up" (covers the gap while Claude re-arms).
LISTEN_GRACE = 45


class Board:
    """Thread-safe status of each job: idle → queued → running → done | error."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._cond = threading.Condition()
        self._jobs = {j: {"status": "idle", "stamp": None, "error": None, "args": {}} for j in JOBS}
        self._waiting = 0
        self._last_listen = 0.0

    def request(self, job: str, args: dict | None = None) -> bool:
        """Queue a job. False when it is unknown or already queued/running."""
        with self._cond:
            if job not in self._jobs or self._jobs[job]["status"] in ACTIVE:
                return False
            self._jobs[job].update(status="queued", error=None, args=dict(args or {}))
            self._cond.notify_all()
            return True

    def cancel(self, job: str) -> None:
        """Drop a queued/running job back to done (if it has a stamp) or idle."""
        with self._cond:
            j = self._jobs.get(job)
            if j and j["status"] in ACTIVE:
                j["status"] = "done" if j["stamp"] else "idle"

    def take(self, timeout: float) -> list[dict]:
        """Block until at least one job is queued (or timeout), then mark every
        queued job running and return them as [{"job", "args"}]."""
        deadline = self._clock() + timeout
        with self._cond:
            self._waiting += 1
            try:
                while True:
                    queued = [k for k in JOBS if self._jobs[k]["status"] == "queued"]
                    if queued:
                        for k in queued:
                            self._jobs[k]["status"] = "running"
                        return [{"job": k, "args": self._jobs[k]["args"]} for k in queued]
                    left = deadline - self._clock()
                    if left <= 0:
                        return []
                    self._cond.wait(left)
            finally:
                self._waiting -= 1
                self._last_listen = self._clock()

    def finish(self, job: str, error: str | None = None, now: datetime | None = None) -> bool:
        with self._cond:
            if job not in self._jobs:
                return False
            when = now or datetime.now()
            # a result kept from an earlier day says which day
            fmt = "%H:%M" if when.date() == datetime.now().date() else "%a %H:%M"
            self._jobs[job].update(status="error" if error else "done", error=error,
                                   stamp=when.strftime(fmt))
            self._last_listen = self._clock()
            return True

    def listening(self) -> bool:
        """Is a Claude session there to pick a queued job up? True while one is
        waiting, working on another job, or was seen moments ago."""
        with self._cond:
            if self._waiting or any(j["status"] == "running" for j in self._jobs.values()):
                return True
            return self._clock() - self._last_listen < LISTEN_GRACE

    def active(self) -> bool:
        with self._cond:
            return any(j["status"] in ACTIVE for j in self._jobs.values())

    def snapshot(self) -> dict:
        with self._cond:
            return {k: dict(v) for k, v in self._jobs.items()}


def normalise_section(payload) -> dict:
    """A job result as a section dict. Accepts a bare list of rows or
    {"rows": [...], "error": ..., "note": ...}."""
    if isinstance(payload, list):
        return {"rows": payload, "error": None}
    if isinstance(payload, dict):
        return {"rows": list(payload.get("rows") or []), "error": payload.get("error"),
                **({"note": payload["note"]} if payload.get("note") else {})}
    return {"rows": [], "error": "result was not a list of rows or a section object"}


# ---------- where the server is ----------

def _private_dir() -> str:
    """The user's own cache dir (not the shared temp dir), owner-only."""
    d = os.environ.get("SUPERHERO_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "superhero")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


# The dashboard always listens here, so its address never changes between starts.
PORT = 8765


def port_file() -> str:
    return os.path.join(_private_dir(), "server.json")  # one port, so one server


def write_port_file(url: str, pid: int, token: str) -> None:
    """Where the running server is, and its token: owner-only, written atomically."""
    path = port_file()
    tmp = f"{path}.{pid}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump({"url": url, "pid": pid, "token": token}, fh)
    os.replace(tmp, path)


_LOOPBACK = re.compile(r"^http://(localhost|127\.0\.0\.1):\d+$")


def _server() -> tuple[str, str] | None:
    """(url, token) of the running server, or None. Only a loopback URL is trusted."""
    if os.environ.get("SUPERHERO_URL"):
        url, token = os.environ["SUPERHERO_URL"].rstrip("/"), os.environ.get("SUPERHERO_TOKEN", "")
    else:
        try:
            with open(port_file()) as fh:
                rec = json.load(fh)
            url, token = str(rec["url"]).rstrip("/"), str(rec.get("token", ""))
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return (url, token) if _LOOPBACK.match(url) else None


def server_url() -> str | None:
    s = _server()
    return s[0] if s else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


# no proxy (HTTP_PROXY must never see the token or Slack results), no redirects
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _call(path: str, body: dict | None = None, timeout: float = 40):
    s = _server()
    if not s:
        raise urllib.error.URLError("no dashboard server recorded")
    url, token = s
    data = json.dumps(body).encode() if body is not None else None
    headers = {"X-Superhero-Token": token}
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url + path, data=data, headers=headers)
    with _OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")


def alive() -> bool:
    try:
        _call("/ping", timeout=3)
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


# ---------- CLI ----------

def _format_job(j: dict) -> str:
    args = "".join(f" --{k} {v}" for k, v in sorted((j.get("args") or {}).items()))
    return j["job"] + args


def cmd_wait() -> int:
    while True:
        try:
            got = _call("/jobs/next?wait=25").get("jobs") or []
        except (urllib.error.URLError, OSError, ValueError):
            print("server stopped")
            return 0
        if got:
            print("\n".join(_format_job(j) for j in got))
            return 0


def cmd_post(job: str, payload=None, error: str | None = None) -> int:
    if job not in JOBS:
        print(f"unknown job {job!r}; expected one of: {', '.join(JOBS)}", file=sys.stderr)
        return 2
    try:
        out = _call("/jobs/result", {"job": job, "payload": payload, "error": error})
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"could not reach the dashboard server: {e}", file=sys.stderr)
        return 1
    print("posted" if out.get("ok") else f"rejected: {out.get('error')}")
    return 0 if out.get("ok") else 1


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "wait":
        return cmd_wait()
    if cmd == "open-items":
        try:
            print(json.dumps(_call("/recap/items"), indent=1))
            return 0
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"could not reach the dashboard server: {e}", file=sys.stderr)
            return 1
    if cmd == "url":
        print(server_url() if alive() else "not running")
        return 0
    if cmd == "done" and len(rest) == 2:
        with open(rest[1]) as fh:
            return cmd_post(rest[0], payload=json.load(fh))
    if cmd == "fail" and len(rest) >= 2:
        return cmd_post(rest[0], error=" ".join(rest[1:]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
