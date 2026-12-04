import pytest

import prs

classify_type, owners_match, shape_pr = prs.classify_type, prs.owners_match, prs.shape_pr


def test_classify_dependabot():
    assert classify_type("dependabot[bot]", "Bump Polly to 8.4.1") == "dependabot"


def test_classify_dependabot_app_login():
    # gh pr list reports the Dependabot app author as "app/dependabot"
    assert classify_type("app/dependabot", "Bump the all-packages group") == "dependabot"


def test_classify_cerebro_by_title():
    assert classify_type("octocat", "[cerebro] add mutation tests") == "cerebro"


def test_classify_cerebro_case_insensitive():
    assert classify_type("octocat", "Cerebro: mutation coverage") == "cerebro"


def test_classify_human_default():
    assert classify_type("octocat", "Fix null ref in scorer") == "human"


def test_owners_match_true_and_false():
    text = "* @cko-issuing/core-payments @cko-issuing/scheme"
    assert owners_match(text, ["core-payments"], "cko-issuing") is True
    assert owners_match(text, ["payments-experience"], "cko-issuing") is False


def test_owners_match_requires_org_prefix():
    # a bare team name without the org prefix must not match
    assert owners_match("* @other-org/core-payments", ["core-payments"], "cko-issuing") is False


def test_matching_teams_returns_matched_slugs_in_order():
    text = "* @cko-issuing/scheme @cko-issuing/processing"
    assert prs.matching_teams(text, ["processing", "scheme", "sdet"], "cko-issuing") == [
        "processing", "scheme"]


def test_shape_pr_fields():
    raw = {
        "url": "u", "title": "t", "author": {"login": "dependabot[bot]"},
        "mergeable": "CONFLICTING", "reviewDecision": "REVIEW_REQUIRED",
        "reviews": [{"author": {"login": "rev1"}, "state": "APPROVED"}],
        "statusCheckRollup": [{"conclusion": "SUCCESS"}],
        "createdAt": "2026-10-28T09:00:00Z", "updatedAt": "2026-10-31T12:00:00Z",
        "repo": "authorization",
    }
    assert shape_pr(raw, required_approvals=2, team="scheme") == {
        "repo": "authorization", "title": "t", "url": "u", "type": "dependabot",
        "checks": "passing", "failing": [], "approvals": 1, "required": 2, "mergeable": "conflicts",
        "team": "scheme", "created": "2026-10-28T09:00:00Z", "updated": "2026-10-31T12:00:00Z",
        "approvers": ["rev1"], "head": "",
    }


def test_shape_pr_ready_when_mergeable_and_approved():
    raw = {
        "url": "u", "title": "Fix bug", "author": {"login": "octocat"},
        "mergeable": "MERGEABLE", "reviewDecision": "APPROVED",
        "reviews": [{"author": {"login": "alice"}, "state": "APPROVED"},
                    {"author": {"login": "bob"}, "state": "APPROVED"}],
        "statusCheckRollup": [{"conclusion": "SUCCESS"}],
        "repo": "risk-engine",
    }
    row = shape_pr(raw, required_approvals=2, team="processing")
    assert row["mergeable"] == "ready" and row["approvals"] == 2 and row["type"] == "human"
    assert row["team"] == "processing" and row["created"] == "" and row["updated"] == ""


def test_approvals_counts_distinct_approvers_not_events():
    # same person approving the same PR nine times counts once
    reviews = [{"author": {"login": "me"}, "state": "APPROVED", "submittedAt": f"2026-10-{d:02d}"}
               for d in range(1, 10)]
    assert prs._count_approvals(reviews) == 1


def test_approvals_uses_latest_state_per_person():
    # approved then later requested changes -> no longer an approval
    reviews = [
        {"author": {"login": "alice"}, "state": "APPROVED", "submittedAt": "2026-10-01"},
        {"author": {"login": "alice"}, "state": "CHANGES_REQUESTED", "submittedAt": "2026-10-02"},
        {"author": {"login": "bob"}, "state": "APPROVED", "submittedAt": "2026-10-03"},
    ]
    assert prs._count_approvals(reviews) == 1  # only bob


def test_shape_pr_checks_failing():
    raw = {"url": "u", "title": "t", "author": {"login": "x"}, "mergeable": "MERGEABLE",
           "reviews": [], "statusCheckRollup": [{"conclusion": "SUCCESS"},
                                                 {"conclusion": "FAILURE"}], "repo": "r"}
    assert shape_pr(raw, 2)["checks"] == "failing"


def test_shape_pr_checks_pending_and_none():
    pending = {"url": "u", "title": "t", "author": {"login": "x"}, "mergeable": "UNKNOWN",
               "reviews": [], "statusCheckRollup": [{"status": "IN_PROGRESS"}], "repo": "r"}
    none = {"url": "u", "title": "t", "author": {"login": "x"}, "mergeable": "UNKNOWN",
            "reviews": [], "statusCheckRollup": [], "repo": "r"}
    assert shape_pr(pending, 2)["checks"] == "pending"
    assert shape_pr(none, 2)["checks"] == "none"


def test_required_approvals_falls_back_to_two(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no protection")
    monkeypatch.setattr(prs, "_gh_api_json", boom)
    assert prs.required_approvals("cko-issuing", "some-repo", "main") == 2


def test_filter_by_type_keeps_listed_types():
    rows = [{"type": "dependabot"}, {"type": "human"}, {"type": "cerebro"}]
    assert prs.filter_by_type(rows, ["dependabot", "cerebro"]) == [
        {"type": "dependabot"}, {"type": "cerebro"}]


def test_filter_by_type_empty_means_all():
    rows = [{"type": "dependabot"}, {"type": "human"}]
    assert prs.filter_by_type(rows, []) == rows
    assert prs.filter_by_type(rows, None) == rows


def test_run_returns_rows_on_success(monkeypatch):
    monkeypatch.setattr(prs, "gather", lambda org, slugs: [{"repo": "r", "type": "dependabot"}])
    assert prs.run("o", ["t"]) == {"rows": [{"repo": "r", "type": "dependabot"}], "error": None}


def test_run_filters_human_prs_by_default(monkeypatch):
    rows = [{"repo": "a", "type": "dependabot"}, {"repo": "b", "type": "human"},
            {"repo": "c", "type": "cerebro"}]
    monkeypatch.setattr(prs, "gather", lambda org, slugs: rows)
    assert [r["type"] for r in prs.run("o", ["t"])["rows"]] == ["dependabot", "cerebro"]


def test_run_returns_error_envelope_on_hard_failure(monkeypatch):
    def boom(org, slugs):
        raise RuntimeError("gh auth required")
    monkeypatch.setattr(prs, "gather", boom)
    res = prs.run("o", ["t"])
    assert res["rows"] == [] and "gh auth required" in res["error"]


def test_team_repo_defaults_raises_when_all_slugs_fail(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("gh down")
    monkeypatch.setattr(prs.subprocess, "run", boom)
    with pytest.raises(RuntimeError):
        prs._team_repo_defaults("o", ["t1", "t2"])


def test_team_repo_defaults_excludes_archived_repos(monkeypatch):
    # The archived filter is applied by jq inside gh, so assert the command
    # carries the `select(.archived | not)` guard that drops archived repos.
    calls = []

    class _Result:
        stdout = "repo-a\tmain\n"

    def fake_run(cmd, *a, **k):
        calls.append(cmd)
        return _Result()

    monkeypatch.setattr(prs.subprocess, "run", fake_run)
    repos = prs._team_repo_defaults("o", ["t1"])
    assert repos == {"repo-a": "main"}
    jq = calls[0][calls[0].index("--jq") + 1]
    assert "select(.archived | not)" in jq


def test_is_auth_error_detects_gh_login():
    assert prs.is_auth_error("error: not logged in to any GitHub hosts. Run gh auth login")
    assert prs.is_auth_error("HTTP 401: Bad credentials")
    assert not prs.is_auth_error("API rate limit exceeded")


def test_pr_error_maps_auth_to_copyable_command():
    msg = prs._pr_error(RuntimeError("gh: Bad credentials (HTTP 401)"))
    assert msg == "GitHub auth expired — run `gh auth login`, then hit Refresh"


def test_pr_error_passes_through_non_auth():
    msg = prs._pr_error(RuntimeError("connection reset"))
    assert msg == "PR gather failed: connection reset"


def test_owned_repos_sweeps_once_then_reuses_the_saved_map(monkeypatch):
    calls = []
    monkeypatch.setattr(prs, "list_team_repos",
                        lambda org, slugs: calls.append(1) or {"authorization": {"branch": "main", "teams": ["scheme"]}})
    first = prs.owned_repos("cko-issuing", ["scheme"], now=1000.0)
    again = prs.owned_repos("cko-issuing", ["scheme"], now=1000.0 + 3600)
    assert first == again and len(calls) == 1
    prs.owned_repos("cko-issuing", ["scheme"], now=1000.0 + (prs.REPO_CACHE_HOURS + 1) * 3600)
    assert len(calls) == 2  # stale after a day
    prs.owned_repos("cko-issuing", ["other-team"], now=1000.0)
    assert len(calls) == 3  # a different team scope never reuses the map
    prs.owned_repos("cko-issuing", ["other-team"], now=1000.0, force=True)
    assert len(calls) == 4


def test_owned_repos_does_not_remember_an_empty_sweep(monkeypatch):
    calls = []
    monkeypatch.setattr(prs, "list_team_repos", lambda org, slugs: calls.append(1) or {})
    prs.owned_repos("o", ["t"], now=1.0)
    prs.owned_repos("o", ["t"], now=2.0)
    assert len(calls) == 2


def test_required_approvals_is_asked_once_per_branch(monkeypatch):
    calls = []
    monkeypatch.setattr(prs, "_gh_api_json", lambda path: calls.append(path) or {
        "required_pull_request_reviews": {"required_approving_review_count": 1}})
    assert prs.required_approvals("o", "repo", "main") == 1
    assert prs.required_approvals("o", "repo", "main") == 1
    assert len(calls) == 1


def test_gh_calls_run_a_few_at_a_time():
    assert prs.GH_WORKERS <= 4


def test_unprotected_branch_is_remembered_but_a_rate_limit_is_not(monkeypatch):
    import subprocess
    calls = []

    def fail_with(stderr):
        def run(path):
            calls.append(path)
            raise subprocess.CalledProcessError(1, "gh", stderr=stderr)
        return run
    monkeypatch.setattr(prs, "_gh_api_json", fail_with("HTTP 403: secondary rate limit"))
    assert prs.required_approvals("o", "busy", "main") == 2
    assert prs.required_approvals("o", "busy", "main") == 2
    assert len(calls) == 2  # asked again: the answer was never learned
    monkeypatch.setattr(prs, "_gh_api_json", fail_with("gh: Branch not protected (HTTP 404)"))
    assert prs.required_approvals("o", "open", "main") == 2
    assert prs.required_approvals("o", "open", "main") == 2
    assert len(calls) == 3  # asked once



def test_failing_checks_carry_name_and_link():
    failing_checks = prs.failing_checks
    rollup = [{"name": "build", "conclusion": "FAILURE",
               "detailsUrl": "https://github.com/o/r/actions/runs/11/job/22"},
              {"name": "lint", "conclusion": "SUCCESS", "detailsUrl": "x"},
              {"context": "ext-ci", "state": "ERROR", "targetUrl": "https://ci.example/1"}]
    assert failing_checks(rollup) == [
        {"name": "build", "url": "https://github.com/o/r/actions/runs/11/job/22"},
        {"name": "ext-ci", "url": "https://ci.example/1"}]


def test_a_check_that_passed_when_run_again_is_not_failing():
    _checks_summary, failing_checks = prs._checks_summary, prs.failing_checks
    build = {"workflowName": "CD", "name": "Build and Publish"}
    rollup = [dict(build, conclusion="CANCELLED", startedAt="2026-12-03T15:09:48Z"),
              dict(build, conclusion="SUCCESS", startedAt="2026-12-03T15:10:12Z"),
              {"workflowName": "CD", "name": "Deploy", "conclusion": "SKIPPED", "startedAt": "2026-12-03T15:11:00Z"}]
    assert _checks_summary(rollup) == "passing" and failing_checks(rollup) == []


def test_the_newest_run_decides_even_when_it_failed():
    _checks_summary = prs._checks_summary
    unit = {"workflowName": "CD", "name": "Unit Test"}
    rollup = [dict(unit, conclusion="CANCELLED", startedAt="2026-12-03T09:56:41Z"),
              dict(unit, conclusion="FAILURE", startedAt="2026-12-03T09:56:44Z")]
    assert _checks_summary(rollup) == "failing"


def test_codeowners_comments_are_not_owners():
    text = "# old rule: * @cko-issuing/scheme\n* @cko-issuing/vault  # was @cko-issuing/processing\n"
    assert prs.matching_teams(text, ["scheme", "processing", "vault"], "cko-issuing") == ["vault"]


def test_ready_needs_githubs_merge_gate_and_no_draft():
    base = {"mergeable": "MERGEABLE", "reviewDecision": "APPROVED"}
    assert prs._mergeable({**base, "mergeStateStatus": "CLEAN"}, 2, 2) == "ready"
    assert prs._mergeable({**base, "mergeStateStatus": "BLOCKED"}, 2, 2) == "blocked"  # required check running
    assert prs._mergeable({**base, "mergeStateStatus": "CLEAN", "isDraft": True}, 2, 2) == "blocked"
    assert prs._mergeable({**base, "reviewDecision": "REVIEW_REQUIRED"}, 2, 2) == "blocked"


def test_a_later_comment_keeps_the_approval():
    reviews = [{"author": {"login": "a"}, "state": "APPROVED", "submittedAt": "2026-12-01T10:00:00Z"},
               {"author": {"login": "a"}, "state": "COMMENTED", "submittedAt": "2026-12-01T11:00:00Z"}]
    assert prs.approvers_of(reviews) == ["a"]


def test_a_failed_pr_list_is_an_error_not_an_empty_repo(monkeypatch):
    def fake(org, repo):
        if repo == "bad":
            raise RuntimeError("HTTP 401: Bad credentials")
        return [{"title": "Bump x", "author": {"login": "dependabot[bot]"}, "url": "u", "baseRefName": "main"}]
    monkeypatch.setattr(prs, "open_prs", fake)
    monkeypatch.setattr(prs, "required_approvals", lambda org, repo, branch: 2)
    out = prs.list_for_repos("cko-issuing", {"good": {"branch": "main", "teams": []},
                                             "bad": {"branch": "main", "teams": []}})
    assert [r["url"] for r in out["rows"]] == ["u"] and out["error"]


def test_approvals_follow_the_prs_target_branch(monkeypatch):
    seen = []
    monkeypatch.setattr(prs, "open_prs", lambda org, repo: [{"title": "Bump", "url": "u", "baseRefName": "release"}])
    monkeypatch.setattr(prs, "required_approvals", lambda org, repo, branch: seen.append(branch) or 1)
    prs._rows_for_repo("o", "r", {"branch": "main", "teams": []})
    assert seen == ["release"]


def test_a_real_failure_under_a_shared_name_is_not_hidden():
    rollup = [{"workflowName": "CI", "name": "test", "conclusion": "FAILURE", "startedAt": "2026-12-01T10:00:00Z"},
              {"workflowName": "CI", "name": "test", "conclusion": "SUCCESS", "startedAt": "2026-12-01T10:05:00Z"}]
    assert prs._checks_summary(rollup) == "failing"
    rollup[0]["conclusion"] = "CANCELLED"  # a cancelled run that passed when it ran again
    assert prs._checks_summary(rollup) == "passing"


def test_a_failed_codeowners_read_is_a_problem_not_a_missing_file(monkeypatch):
    import subprocess

    def fake(path):
        if "a/contents" in path:
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 404: Not Found")
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502: Bad Gateway")
    monkeypatch.setattr(prs, "_gh_api_json", fake)
    monkeypatch.setattr(prs, "_team_repos", lambda org, slugs: ({"a": "main", "b": "main"}, ["t2"]))
    with pytest.raises(prs.IncompleteOwnership) as e:
        prs.list_team_repos("o", ["t1", "t2"])
    assert e.value.owned == {} and len(e.value.problems) == 2  # team t2 unlisted, b's CODEOWNERS unreadable
    import os
    with pytest.raises(prs.IncompleteOwnership):
        prs.owned_repos("o", ["t1", "t2"], now=1.0)
    assert not os.path.exists(prs._repo_cache_path())  # never cached
