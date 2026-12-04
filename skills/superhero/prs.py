"""Gather open PRs for the active team's owned repos (by CODEOWNERS) via the gh CLI.

Pure helpers (classify_type, owners_match, shape_pr) are unit-tested; the gh/
API wrappers are exercised by the end-to-end smoke run.
"""

import base64
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import config

# How many gh calls run at once. GitHub's secondary rate limit punishes bursts
# (and then blocks search for minutes), so keep this low: a slightly slower
# gather beats a locked-out one.
GH_WORKERS = 4
# The ownership sweep (one CODEOWNERS read per accessible repo) is the biggest
# burst and its answer rarely changes, so it is kept on disk for this long.
REPO_CACHE_HOURS = 24

_CODEOWNERS_PATHS = [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]

# Substrings that mark a gh failure as an auth lapse (rather than a transient
# API error) — used to show a one-click "re-login" banner instead of a raw dump.
_AUTH_HINTS = ("gh auth login", "not logged in", "authentication required",
               "requires authentication", "bad credentials", "401", "no token")


def is_auth_error(text: str) -> bool:
    low = (text or "").lower()
    return any(h in low for h in _AUTH_HINTS)


def _pr_error(e) -> str:
    """Banner text for a failed PR gather. Auth lapses get a backticked command
    the dashboard turns into a copy button; everything else is surfaced raw."""
    msg = str(e)
    if is_auth_error(msg):
        return "GitHub auth expired — run `gh auth login`, then hit Refresh"
    return f"PR gather failed: {msg}"

# Check conclusions / states that mean a failure or a not-yet-done check.
_FAIL = {"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE", "ERROR"}
_PENDING = {"QUEUED", "IN_PROGRESS", "PENDING", "EXPECTED", "WAITING"}
_PASS = {"SUCCESS", "NEUTRAL", "SKIPPED"}


# ---------- pure helpers ----------

def classify_type(author_login: str, title: str) -> str:
    # Dependabot's login varies: "dependabot[bot]" via the API, "app/dependabot" via gh.
    if "dependabot" in (author_login or "").lower():
        return "dependabot"
    if "cerebro" in (title or "").lower():
        return "cerebro"
    return "human"


def matching_teams(codeowners_text: str, team_slugs: list[str], org: str) -> list[str]:
    """Team slugs (in team_slugs order) whose @{org}/{slug} token is an owner in
    an active CODEOWNERS rule. Comments (whole-line or after a #) don't count,
    so a commented-out rule can't make a repo look like the team's."""
    words = {w.lower() for line in codeowners_text.splitlines()
             for w in line.split("#", 1)[0].split()[1:]}
    return [slug for slug in team_slugs if f"@{org}/{slug}".lower() in words]


def owners_match(codeowners_text: str, team_slugs: list[str], org: str) -> bool:
    return bool(matching_teams(codeowners_text, team_slugs, org))


def _check_state(check: dict) -> str:
    concl = (check.get("conclusion") or "").upper()
    status = (check.get("status") or "").upper()
    state = (check.get("state") or "").upper()
    if concl in _FAIL or state in _FAIL:
        return "fail"
    if concl in _PASS or state == "SUCCESS":
        return "pass"
    if status in _PENDING or state in _PENDING or (not concl and not state):
        return "pending"
    return "pass"


# Outcomes a later run of the same check may stand in for: the run never gave a
# verdict. A real failure is never hidden this way, because display names aren't
# unique (two workflows called "CI" can both have a "test" job).
_SUPERSEDABLE = {"CANCELLED", "SKIPPED", "STALE", "NEUTRAL"}


def _supersedable(c: dict) -> bool:
    return ((c.get("conclusion") or "").upper() in _SUPERSEDABLE
            or (c.get("state") or "").upper() in _SUPERSEDABLE)


def latest_checks(rollup: list[dict]) -> list[dict]:
    """The checks that say how the PR stands. A check that was cancelled (or
    skipped) and then ran again shows up twice in GitHub's rollup; the newest run
    replaces those. Any real failure under the same name is kept."""
    groups: dict[tuple, list[tuple[str, int, dict]]] = {}
    for i, c in enumerate(rollup or []):
        key = (c.get("workflowName") or "", c.get("name") or c.get("context") or f"#{i}")
        when = c.get("startedAt") or c.get("createdAt") or c.get("completedAt") or ""
        groups.setdefault(key, []).append((when, i, c))
    keep: list[tuple[int, dict]] = []
    for runs in groups.values():
        runs.sort(key=lambda t: (t[0], t[1]))
        newest = runs[-1]
        keep.append((newest[1], newest[2]))
        keep.extend((i, c) for _w, i, c in runs[:-1] if not _supersedable(c))
    return [c for _i, c in sorted(keep, key=lambda t: t[0])]


def _checks_summary(rollup: list[dict]) -> str:
    rollup = latest_checks(rollup)
    if not rollup:
        return "none"
    states = [_check_state(c) for c in rollup]
    if "fail" in states:
        return "failing"
    if "pending" in states:
        return "pending"
    return "passing"


def failing_checks(rollup: list[dict]) -> list[dict]:
    """The failed checks, each as {"name", "url"} (the run or status page)."""
    out = []
    for c in latest_checks(rollup):
        if _check_state(c) != "fail":
            continue
        name = c.get("name") or c.get("context") or c.get("workflowName") or "check"
        out.append({"name": name, "url": c.get("detailsUrl") or c.get("targetUrl") or ""})
    return out


# GitHub's own merge gate: these states mean a merge would be refused right now
# (required checks or reviews missing, a draft, the branch behind its base).
_MERGE_BLOCKED = {"BLOCKED", "BEHIND", "DIRTY", "DRAFT", "UNKNOWN"}


def _mergeable(raw: dict, approvals: int, required: int) -> str:
    """ready only when GitHub would merge it now: no conflicts, not a draft, no
    unmet merge gate (mergeStateStatus), no requested changes, enough approvals."""
    m = (raw.get("mergeable") or "").upper()
    decision = (raw.get("reviewDecision") or "").upper()
    gate = (raw.get("mergeStateStatus") or "").upper()
    if m == "CONFLICTING" or gate == "DIRTY":
        return "conflicts"
    if raw.get("isDraft") or gate in _MERGE_BLOCKED:
        return "blocked"
    if m == "MERGEABLE" and decision not in ("CHANGES_REQUESTED", "REVIEW_REQUIRED") and approvals >= required:
        return "ready"
    return "blocked"


def approvers_of(reviews: list[dict]) -> list[str]:
    """Distinct reviewer logins whose *latest* review is an approval.

    Using the latest state avoids overcounting: one person approving repeatedly,
    or approving then later requesting changes, resolves to a single current state.
    """
    latest: dict[str, tuple[str, str]] = {}
    for r in reviews:
        login = (r.get("author") or {}).get("login", "")
        key = r.get("submittedAt") or ""
        state = (r.get("state") or "").upper()
        if state not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            continue  # a comment (or pending review) leaves the earlier verdict standing
        if login not in latest or key >= latest[login][0]:
            latest[login] = (key, state)
    return [login for login, (_, state) in latest.items() if state == "APPROVED"]


def _count_approvals(reviews: list[dict]) -> int:
    return len(approvers_of(reviews))


def shape_pr(raw: dict, required_approvals: int, team: str = "") -> dict:
    author = (raw.get("author") or {}).get("login", "")
    approvals = _count_approvals(raw.get("reviews", []))
    return {
        "repo": raw.get("repo", ""),
        "title": raw.get("title", ""),
        "url": raw.get("url", ""),
        "type": classify_type(author, raw.get("title", "")),
        "checks": _checks_summary(raw.get("statusCheckRollup") or []),
        "failing": failing_checks(raw.get("statusCheckRollup") or []),
        "approvals": approvals,
        "required": required_approvals,
        "mergeable": _mergeable(raw, approvals, required_approvals),
        "team": team,
        "created": raw.get("createdAt", ""),
        "updated": raw.get("updatedAt", ""),
        "approvers": approvers_of(raw.get("reviews", [])),
        "head": raw.get("headRefOid", ""),
    }


# ---------- gh / API wrappers ----------

def _gh_json(args: list[str]):
    out = subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _gh_api_json(path: str):
    return _gh_json(["api", path])


def _team_repo_defaults(org: str, team_slugs: list[str]) -> dict[str, str]:
    return _team_repos(org, team_slugs)[0]


def _team_repos(org: str, team_slugs: list[str]) -> tuple[dict[str, str], list[str]]:
    """{repo_name: default_branch} for every *non-archived* repo the teams can
    access (paginated).

    Archived repos are dropped at the source (via the jq `select`) — they take no
    new PRs, so their presence only clutters the dashboard.

    Raises if *every* team listing fails — that is a hard failure (e.g. gh not
    authenticated), which must be surfaced, not silently treated as "no repos".
    Returns ({repo: branch}, [slugs whose listing failed]).
    """
    repos: dict[str, str] = {}
    failures = 0
    failed: list[str] = []
    for slug in team_slugs:
        try:
            out = subprocess.run(
                ["gh", "api", "--paginate", f"orgs/{org}/teams/{slug}/repos?per_page=100",
                 "--jq", '.[] | select(.archived | not) | .name + "\t" + (.default_branch // "main")'],
                capture_output=True, text=True, check=True,
            ).stdout
        except Exception as e:  # noqa: BLE001
            print(f"[prs] team repo list failed for {slug}: {e}", file=sys.stderr)
            failures += 1
            failed.append(slug)
            continue
        for line in out.splitlines():
            if not line.strip():
                continue
            name, _, branch = line.partition("\t")
            repos.setdefault(name, branch or "main")
    if team_slugs and failures == len(team_slugs):
        raise RuntimeError(f"could not list repos for any team ({failures} slug(s) failed)")
    return repos, failed


def _fetch_codeowners(org: str, repo: str, branch: str) -> str:
    """The repo's CODEOWNERS, "" when it has none. Only a missing file (404)
    moves on to the next location; any other failure raises, so a lookup that
    went wrong is never read as "not the team's repo"."""
    for path in _CODEOWNERS_PATHS:
        try:
            data = _gh_api_json(f"repos/{org}/{repo}/contents/{path}?ref={branch}")
            return base64.b64decode(data.get("content", "")).decode("utf-8", "replace")
        except subprocess.CalledProcessError as e:
            if "404" in (e.stderr or "") or "not found" in (e.stderr or "").lower():
                continue
            raise RuntimeError(f"CODEOWNERS of {repo}: {(e.stderr or '').strip() or e}") from e
    return ""


class IncompleteOwnership(Exception):
    """Some teams or repos couldn't be checked: carries what could be. Never
    cached, and never used for counts that get cached."""

    def __init__(self, owned: dict[str, dict], problems: list[str]):
        self.owned, self.problems = owned, problems
        super().__init__(f"ownership check incomplete ({len(problems)}): " + "; ".join(problems[:3])
                         + ("…" if len(problems) > 3 else ""))


def list_team_repos(org: str, team_slugs: list[str]) -> dict[str, dict]:
    """Return {repo_name: {"branch": str, "teams": [slug, ...]}} for repos the teams
    can access whose CODEOWNERS actually names one of the teams (true ownership,
    not mere access).

    Code search proved unreliable (it under-returns), so this enumerates the
    teams' accessible repos and reads each repo's CODEOWNERS to confirm, in
    parallel to keep the run fast.
    """
    candidates, failed = _team_repos(org, team_slugs)
    problems = [f"team {s} not listed" for s in failed]

    def check(item: tuple[str, str]):
        name, branch = item
        try:
            teams = matching_teams(_fetch_codeowners(org, name, branch), team_slugs, org)
        except RuntimeError as e:
            return ("!", str(e))
        return (name, {"branch": branch, "teams": teams}) if teams else None

    owned: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=GH_WORKERS) as ex:
        for res in ex.map(check, candidates.items()):
            if res and res[0] == "!":
                problems.append(res[1])
            elif res:
                owned[res[0]] = res[1]
    if problems:
        raise IncompleteOwnership(owned, problems)
    return owned


def _repo_cache_path() -> str:
    base = os.environ.get("SUPERHERO_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "superhero")
    return os.path.join(base, f"repos-{config.PROFILE_NAME}.json")


def owned_repos(org: str, team_slugs: list[str], now: float | None = None, force: bool = False) -> dict[str, dict]:
    """list_team_repos, remembered on disk for REPO_CACHE_HOURS so a dashboard
    start does not re-read every repo's CODEOWNERS. `force` (or the env var
    SUPERHERO_REFRESH_REPOS=1) redoes the sweep, e.g. after a repo changes hands."""
    now = time.time() if now is None else now
    path = _repo_cache_path()
    force = force or os.environ.get("SUPERHERO_REFRESH_REPOS") == "1"
    if not force:
        try:
            with open(path) as fh:
                saved = json.load(fh)
            fresh = now - saved["at"] < REPO_CACHE_HOURS * 3600
            if fresh and saved["org"] == org and saved["slugs"] == sorted(team_slugs) and saved["map"]:
                return saved["map"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # no usable cache: sweep the repos below
    repo_map = list_team_repos(org, team_slugs)
    if repo_map:  # never remember an empty answer: that is usually a failed sweep
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                json.dump({"at": now, "org": org, "slugs": sorted(team_slugs), "map": repo_map}, fh)
        except OSError:
            pass  # caching is an optimisation: an unwritable cache just means a sweep next time
    return repo_map


_REQUIRED: dict[tuple[str, str, str], int] = {}


def required_approvals(org: str, repo: str, branch: str) -> int:
    """Required approving reviews from branch protection (2 when unreadable).
    Remembered for the life of the server, so Refresh costs one call per repo
    instead of two."""
    key = (org, repo, branch)
    if key in _REQUIRED:
        return _REQUIRED[key]
    try:
        data = _gh_api_json(f"repos/{org}/{repo}/branches/{branch}/protection")
        _REQUIRED[key] = int(data["required_pull_request_reviews"]["required_approving_review_count"])
        return _REQUIRED[key]
    except subprocess.CalledProcessError as e:
        # "no protection on this branch" is a settled answer worth remembering; a
        # rate limit or network blip is not, so those are asked again next time.
        if any(h in (e.stderr or "").lower() for h in ("404", "not found", "not protected")):
            _REQUIRED[key] = 2
        return 2
    except Exception:  # noqa: BLE001
        _REQUIRED[key] = 2  # protected, but without a review-count rule
        return 2


def open_prs(org: str, repo: str) -> list[dict]:
    """Open PRs of one repo. A failed `gh pr list` raises with gh's own message
    (so an expired login is recognised) instead of looking like an empty repo."""
    fields = ("number,title,author,headRefName,headRefOid,baseRefName,isDraft,mergeable,"
              "mergeStateStatus,reviewDecision,reviews,statusCheckRollup,url,createdAt,updatedAt")
    try:
        return _gh_json(
            ["pr", "list", "-R", f"{org}/{repo}", "--state", "open", "--json", fields, "--limit", "100"]
        )
    except subprocess.CalledProcessError as e:
        raise RuntimeError((e.stderr or e.stdout or "").strip() or f"gh exited {e.returncode}") from e


def _rows_for_repo(org: str, repo: str, info: dict) -> list[dict]:
    team = ", ".join(info["teams"])
    rows = []
    for pr in open_prs(org, repo):
        # approvals follow the rules of the branch the PR targets, not just the default one
        required = required_approvals(org, repo, pr.get("baseRefName") or info["branch"])
        rows.append(shape_pr({**pr, "repo": repo}, required, team))
    return rows


class PartialGather(Exception):
    """Some repos couldn't be listed: carries the rows that could."""

    def __init__(self, rows: list[dict], failed: dict[str, str]):
        self.rows, self.failed = rows, failed
        first = next(iter(failed.values()), "")
        super().__init__(first if len(failed) == 1 else
                         f"couldn't list PRs for {len(failed)} repos ({', '.join(sorted(failed)[:5])}"
                         f"{'…' if len(failed) > 5 else ''}): {first}")


def _gather_for_map(org: str, repo_map: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    failed: dict[str, str] = {}

    def one(item):
        repo, info = item
        try:
            return repo, _rows_for_repo(org, repo, info), None
        except Exception as e:  # noqa: BLE001 - reported below, never swallowed
            return repo, [], str(e)

    with ThreadPoolExecutor(max_workers=GH_WORKERS) as ex:
        for repo, part, err in ex.map(one, repo_map.items()):
            rows.extend(part)
            if err is not None:
                print(f"[prs] pr list failed for {repo}: {err}", file=sys.stderr)
                failed[repo] = err
    if failed:
        raise PartialGather(rows, failed)
    return rows


def gather(org: str, team_slugs: list[str]) -> list[dict]:
    repos = list_team_repos(org, team_slugs)
    print(f"[prs] {len(repos)} owned repos resolved", file=sys.stderr)
    return _gather_for_map(org, repos)


def list_for_repos(org: str, repo_map: dict[str, dict]) -> dict:
    """Like run(), but over a pre-resolved {repo: {branch, teams}} map — skips the
    CODEOWNERS ownership sweep, so a refresh is fast. Rows filtered to PR_TYPES."""
    try:
        rows = filter_by_type(_gather_for_map(org, repo_map), config.PR_TYPES)
        return {"rows": rows, "error": None}
    except PartialGather as e:  # show what could be listed, and say what's missing
        return {"rows": filter_by_type(e.rows, config.PR_TYPES), "error": _pr_error(e)}
    except Exception as e:  # noqa: BLE001
        return {"rows": [], "error": _pr_error(e)}


def filter_by_type(rows: list[dict], types) -> list[dict]:
    """Keep only rows whose type is in `types`. Empty/None `types` means keep all."""
    if not types:
        return rows
    allowed = set(types)
    return [r for r in rows if r.get("type") in allowed]


def run(org: str, team_slugs: list[str]) -> dict:
    """Return {"rows": [...], "error": None} on success, or {"rows": [], "error": str}
    on a hard failure, so the dashboard shows an error banner instead of a silent
    empty PR section. Rows are filtered to config.PR_TYPES (default: bot/cerebro)."""
    try:
        rows = filter_by_type(gather(org, team_slugs), config.PR_TYPES)
        return {"rows": rows, "error": None}
    except PartialGather as e:
        return {"rows": filter_by_type(e.rows, config.PR_TYPES), "error": _pr_error(e)}
    except Exception as e:  # noqa: BLE001
        return {"rows": [], "error": _pr_error(e)}


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--org", default=config.ORG)
    args = ap.parse_args()
    json.dump(run(args.org, config.TEAM_SLUGS), sys.stdout)
