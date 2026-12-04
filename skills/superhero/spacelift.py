"""Spacelift (Terraform) data for the dashboard: stacks currently drifted &
awaiting confirmation. Pure classification/shaping is
unit-tested; the spacectl IO wrappers are exercised by the smoke run."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import config

_AUTH_HINTS = ("401 bad credentials", "could not build the session", "spacelift_api_key",
               "not logged in", "please log in", "unauthorized", "token has expired",
               "token is expired", "no credentials")


# ---------- pure classification ----------

def in_scope(stack: dict, squads: list[str]) -> bool:
    labels = set(stack.get("labels") or [])
    return any(f"squad:{sq}" in labels for sq in squads)


def is_drift_awaiting(run: dict) -> bool:
    return bool(run.get("driftDetection")) and (run.get("state") == "UNCONFIRMED")


def is_auth_error(stderr: str) -> bool:
    low = (stderr or "").lower()
    return any(h in low for h in _AUTH_HINTS)


# ---------- url + shaping ----------

def stack_url(stack: dict) -> str:
    return f"{config.SPACELIFT_ACCOUNT_URL}/stack/{stack.get('id', '')}"


def _iso(epoch) -> str:
    try:
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def run_url(stack: dict, run: dict) -> str:
    return f"{stack_url(stack)}/run/{run['id']}" if run.get("id") else stack_url(stack)


def delta_of(run: dict) -> dict | None:
    """What the drift run would change: {"add", "change", "delete"} resource
    counts, or None when Spacelift has no plan summary for it."""
    d = run.get("delta")
    if not isinstance(d, dict):
        return None
    try:
        return {"add": int(d.get("addCount") or 0), "change": int(d.get("changeCount") or 0),
                "delete": int(d.get("deleteCount") or 0)}
    except (TypeError, ValueError):
        return None


def shape_drift(stack: dict, run: dict) -> dict:
    return {
        "stack": stack.get("name", stack.get("id", "")),
        "state": stack.get("state", run.get("state", "")),
        "since": _iso(run.get("createdAt")),
        "url": run_url(stack, run),
        "delta": delta_of(run),
    }


# ---------- spacectl IO + gather ----------

def _spacectl_json(args: list[str]):
    """Run `spacectl <args> -o json` against the currently-selected profile
    (spacectl has no per-call --profile flag; select it with `spacectl profile
    select <alias>`). Returns (data, "") on success or (None, stderr) on failure."""
    try:
        p = subprocess.run(
            ["spacectl", *args, "--output", "json"],
            capture_output=True, text=True,
        )
        if p.returncode != 0:
            return None, p.stderr
        return json.loads(p.stdout), ""
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def list_stacks():
    return _spacectl_json(["stack", "list"])


def stack_runs(slug: str, n: int = 10):
    """The stack's latest runs. Raises when spacectl can't list them, so a
    lookup failure is reported rather than read as "no drift"."""
    data, err = _spacectl_json(["stack", "run", "list", "--id", slug, "--max-results", str(n)])
    if data is None:
        raise RuntimeError(err.strip() or "run list failed")
    return data


def _error_banner(stderr: str) -> str:
    if is_auth_error(stderr):
        return (f"Spacelift auth expired — run `spacectl profile login "
                f"{config.SPACELIFT_PROFILE}`, then hit Refresh")
    return f"Spacelift unavailable ({config.SPACELIFT_PROFILE})"


LOGIN_TIMEOUT = 180


def login_command() -> list[str]:
    """Browser sign-in for the configured profile. With --method and --endpoint
    given, spacectl asks nothing in the terminal: it opens the Spacelift SSO page
    and waits for the browser to call back."""
    return ["spacectl", "profile", "login", "--method", "browser",
            "--endpoint", config.SPACELIFT_ACCOUNT_URL, config.SPACELIFT_PROFILE]


def login(timeout: float = LOGIN_TIMEOUT, run=subprocess.run) -> dict:
    """Run the browser sign-in and wait for it. {"ok": True} once spacectl has a
    session again, else {"ok": False, "error": why}."""
    try:
        p = run(login_command(), capture_output=True, text=True, stdin=subprocess.DEVNULL,
                timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Sign-in was not completed in the browser in time. Try again."}
    except OSError as e:
        return {"ok": False, "error": f"could not run spacectl: {e}"}
    if p.returncode != 0:
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-1:] or ["spacectl login failed"]
        return {"ok": False, "error": tail[0][:200]}
    return {"ok": True, "error": None}


def _most_recent(runs: list[dict]):
    """The run flagged isMostRecent, else the newest (runs come back newest-first),
    else None — so a drift can't vanish just because the flag is absent."""
    return next((r for r in runs if r.get("isMostRecent")), runs[0] if runs else None)


def gather(squads: list[str]) -> dict:
    stacks, err = list_stacks()
    if err:
        banner = _error_banner(err)
        return {"drifts": {"rows": [], "error": banner}}

    scope = [s for s in (stacks or []) if in_scope(s, squads)]

    def drift_for(stack):
        try:
            run = _most_recent(stack_runs(stack["id"], 5))
        except RuntimeError as e:
            print(f"[spacelift] runs of {stack['id']} unreadable: {e}", file=sys.stderr)
            return {"unchecked": stack["id"]}
        if run and is_drift_awaiting(run):
            return shape_drift(stack, run)
        return None

    unconfirmed = [s for s in scope if s.get("state") == "UNCONFIRMED"]
    print(f"[spacelift] scope {len(scope)} | unconfirmed {len(unconfirmed)}", file=sys.stderr)

    drifts: list[dict] = []
    unchecked: list[str] = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for d in ex.map(drift_for, unconfirmed):
            if d and "unchecked" in d:
                unchecked.append(d["unchecked"])
            elif d:
                drifts.append(d)

    return {"drifts": {"rows": drifts, "error": None, "unchecked": unchecked}}


if __name__ == "__main__":
    json.dump(gather(config.SPACELIFT_SQUADS), sys.stdout)

