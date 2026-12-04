import prs
from second_review import awaiting_second_review, nudge_text


def row(approvers, approvals=1, required=2, type="dependabot", checks="passing", mergeable="blocked",
        repo="authorization", title="Bump x", url="https://gh/1"):
    return {"approvers": approvers, "approvals": approvals, "required": required, "type": type,
            "checks": checks, "mergeable": mergeable, "repo": repo, "title": title, "url": url}


def test_includes_my_approved_under_required():
    assert awaiting_second_review([row(["me"])], "me")  # 1/2, passing, no conflict -> in


def test_excludes_when_not_my_approval():
    assert awaiting_second_review([row(["someone"])], "me") == []


def test_excludes_when_requirement_met():
    assert awaiting_second_review([row(["me", "you"], approvals=2)], "me") == []


def test_excludes_human_even_if_present():
    assert awaiting_second_review([row(["me"], type="human")], "me") == []


def test_excludes_failing_checks_and_conflicts():
    assert awaiting_second_review([row(["me"], checks="failing")], "me") == []
    assert awaiting_second_review([row(["me"], mergeable="conflicts")], "me") == []


def test_approvers_latest_state_distinct():
    reviews = [{"author": {"login": "me"}, "state": "APPROVED", "submittedAt": "2026-10-01"},
               {"author": {"login": "me"}, "state": "APPROVED", "submittedAt": "2026-10-02"},
               {"author": {"login": "x"}, "state": "APPROVED", "submittedAt": "2026-10-01"},
               {"author": {"login": "x"}, "state": "CHANGES_REQUESTED", "submittedAt": "2026-10-03"}]
    assert sorted(prs.approvers_of(reviews)) == ["me"]


def test_nudge_text_lists_rows_and_links():
    t = nudge_text([row(["me"], repo="authorization", title="Bump x", url="https://gh/1")])
    assert "https://gh/1" in t and "authorization" in t
    assert nudge_text([]) == ""
