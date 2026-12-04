"""Merge a single PR via the gh CLI.

This is the one action the superhero dashboard can take. Everything else is
read-only; a merge is irreversible, so the endpoint that calls this validates
the URL (it must be a PR URL under the active org) and the UI confirms first.
"""

import re
import subprocess

import config

_METHOD_FLAG = {"squash": "--squash", "merge": "--merge", "rebase": "--rebase"}

# Default merge method for the dashboard button.
METHOD = "squash"


def pr_url_pattern(org: str) -> re.Pattern:
    """A GitHub PR URL under the given org, e.g. https://github.com/<org>/<repo>/pull/123."""
    return re.compile(rf"^https://github\.com/{re.escape(org)}/[A-Za-z0-9._-]+/pull/\d+$")


def is_valid_pr_url(url: str, org: str) -> bool:
    return bool(url and pr_url_pattern(org).match(url))


def _run_ids(urls: list[str], org: str) -> list[tuple[str, str]]:
    """(repo, run id) for each GitHub Actions run URL under the org, deduplicated."""
    pat = re.compile(rf"^https://github\.com/{re.escape(org)}/([A-Za-z0-9._-]+)/actions/runs/(\d+)(?:/|$)")
    seen, out = set(), []
    for u in urls or []:
        m = pat.match(u or "")
        if m and m.groups() not in seen:
            seen.add(m.groups())
            out.append(m.groups())
    return out


def rerun_failed(urls: list[str], org: str | None = None, run=subprocess.run) -> dict:
    """Re-run the failed jobs of the GitHub Actions runs behind failing checks.
    Only Actions run URLs under the active org are accepted; other checks (an
    external CI) can only be opened, not re-run from here."""
    org = config.ORG if org is None else org
    targets = _run_ids(urls, org)
    if not targets:
        return {"ok": False, "error": "no GitHub Actions run to re-run"}
    for repo, run_id in targets:
        try:
            run(["gh", "run", "rerun", run_id, "--failed", "-R", f"{org}/{repo}"],
                capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as e:
            return {"ok": False, "error": (e.stderr or e.stdout or "").strip() or f"gh exited {e.returncode}"}
        except OSError as e:
            return {"ok": False, "error": str(e)}
    return {"ok": True, "error": None, "runs": len(targets)}


_SHA = re.compile(r"^[0-9a-f]{40}$")


def merge_pr(url: str, method: str = METHOD, org: str | None = None, head: str | None = None) -> dict:
    """Squash-merge (or merge/rebase) the PR at `url`. Returns
    {"ok": bool, "error": str|None, "queued": bool}. Rejects any URL that isn't
    a PR under the active org before shelling out to gh.

    `head` is the commit the superhero was shown: the merge only goes through if
    the branch still points there (`--match-head-commit`), so a push after the
    page loaded can't be merged unseen. A merge queue or auto-merge can accept
    the request without merging yet: that comes back as queued, not merged."""
    org = config.ORG if org is None else org
    if not is_valid_pr_url(url, org):
        return {"ok": False, "error": f"not a {org} PR URL"}
    flag = _METHOD_FLAG.get(method, "--squash")
    m = _SHA.fullmatch(head or "")
    pin = ["--match-head-commit", m.group(0)] if m else []
    try:
        subprocess.run(["gh", "pr", "merge", url, flag, *pin], capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or e.stdout or "").strip() or f"gh exited {e.returncode}"
        return {"ok": False, "error": msg}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    # GitHub took the request; now ask whether it merged or only queued it. If that
    # check fails, say so: retrying the merge would be the wrong move.
    try:
        state = subprocess.run(["gh", "pr", "view", url, "--json", "state", "--jq", ".state"],
                               capture_output=True, text=True, check=True).stdout.strip().upper()
    except (subprocess.CalledProcessError, OSError):
        return {"ok": True, "error": None, "queued": True, "unverified": True}
    return {"ok": True, "error": None, "queued": state != "MERGED"}
