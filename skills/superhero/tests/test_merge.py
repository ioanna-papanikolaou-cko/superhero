import subprocess

import merge


def test_is_valid_pr_url_accepts_org_pr():
    assert merge.is_valid_pr_url("https://github.com/cko-issuing/authorization/pull/42", "cko-issuing")


def test_is_valid_pr_url_rejects_foreign_and_nonpr():
    org = "cko-issuing"
    assert not merge.is_valid_pr_url("https://github.com/evil/authorization/pull/42", org)
    assert not merge.is_valid_pr_url("https://github.com/cko-issuing/authorization/issues/42", org)
    assert not merge.is_valid_pr_url("https://example.com/cko-issuing/authorization/pull/42", org)
    assert not merge.is_valid_pr_url("", org)


def test_merge_pr_rejects_bad_url_without_calling_gh(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("gh must not run for an invalid URL")
    monkeypatch.setattr(subprocess, "run", boom)
    out = merge.merge_pr("https://github.com/evil/x/pull/1", org="cko-issuing")
    assert out["ok"] is False and "cko-issuing" in out["error"]


def test_merge_pr_success(monkeypatch):
    calls = {}

    def fake_run(args, **k):
        calls["merge" if "merge" in args else "view"] = args
        return subprocess.CompletedProcess(args, 0, stdout="MERGED" if "view" in args else "", stderr="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    out = merge.merge_pr("https://github.com/cko-issuing/authorization/pull/7", org="cko-issuing")
    assert out == {"ok": True, "error": None, "queued": False}
    assert "--squash" in calls["merge"] and "--match-head-commit" not in calls["merge"]


def test_merge_is_pinned_to_the_commit_shown_and_queued_is_not_merged(monkeypatch):
    calls = []

    def fake_run(args, **k):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="OPEN" if "view" in args else "", stderr="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    sha = "a" * 40
    out = merge.merge_pr("https://github.com/cko-issuing/authorization/pull/7", org="cko-issuing", head=sha)
    assert calls[0][-2:] == ["--match-head-commit", sha]
    assert out["ok"] is True and out["queued"] is True  # a merge queue took it; still open


def test_merge_pr_surfaces_gh_error(monkeypatch):
    def fail_run(args, **k):
        raise subprocess.CalledProcessError(1, args, output="", stderr="not mergeable")
    monkeypatch.setattr(subprocess, "run", fail_run)
    out = merge.merge_pr("https://github.com/cko-issuing/authorization/pull/7", org="cko-issuing")
    assert out["ok"] is False and "not mergeable" in out["error"]
