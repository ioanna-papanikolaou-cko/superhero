import spacelift

in_scope, is_auth_error = spacelift.in_scope, spacelift.is_auth_error
is_drift_awaiting, shape_drift = spacelift.is_drift_awaiting, spacelift.shape_drift


def s(labels, state="FINISHED", id="payments-rds:prod"):
    return {"id": id, "name": id, "labels": labels, "state": state}


def r(drift=False, state="FINISHED", created=1000, id="R1"):
    return {"id": id, "driftDetection": drift, "state": state, "createdAt": created,
            "title": "t", "triggeredBy": "x", "commit": {"authorLogin": "me"}}


def test_scope():
    assert in_scope(s(["squad:payments"]), ["payments", "processing"]) is True
    assert in_scope(s(["squad:risk-and-fraud"]), ["payments"]) is False


def test_drift_awaiting_only_when_drift_and_unconfirmed():
    assert is_drift_awaiting(r(drift=True, state="UNCONFIRMED")) is True
    assert is_drift_awaiting(r(drift=True, state="FINISHED")) is False   # reconciled
    assert is_drift_awaiting(r(drift=False, state="UNCONFIRMED")) is False  # push, not drift


def test_shape_drift_links_to_stack():
    row = shape_drift(s(["env:prod"], state="UNCONFIRMED", id="payments-x:prod"),
                      r(drift=True, state="UNCONFIRMED"))
    assert row["url"].endswith("/stack/payments-x:prod/run/R1")  # straight to the drift run
    assert row["state"] == "UNCONFIRMED"
    assert row["delta"] is None  # no plan summary on this run


def test_drift_delta_is_the_plan_summary():
    delta_of = spacelift.delta_of
    assert delta_of({"delta": {"addCount": 1, "changeCount": 0, "deleteCount": 1, "resources": 2}}) == {
        "add": 1, "change": 0, "delete": 1}
    assert delta_of({"delta": None}) is None


def test_is_auth_error():
    assert is_auth_error("... 401 Bad credentials []") is True
    assert is_auth_error("could not build the session ...") is True
    # the real "stale session" message spacectl prints
    assert is_auth_error("2026/11/05 13:54:15 You are not logged in, could not find stacks") is True
    assert is_auth_error("401 Unauthorized") is True
    assert is_auth_error("your token has expired") is True
    assert is_auth_error("totally fine") is False


def test_gather_returns_error_envelope_on_auth_failure(monkeypatch):
    monkeypatch.setattr(spacelift, "_spacectl_json",
                        lambda args: (None, "could not build the session: 401 Bad credentials"))
    out = spacelift.gather(["payments"])
    assert "deployments" not in out and out["drifts"]["rows"] == []
    assert "login" in out["drifts"]["error"].lower()
    assert config_profile() in out["drifts"]["error"]


def config_profile():
    import config
    return config.SPACELIFT_PROFILE


def test_most_recent_prefers_flag_then_first_then_none():
    assert spacelift._most_recent([{"id": "a"}, {"id": "b", "isMostRecent": True}])["id"] == "b"
    assert spacelift._most_recent([{"id": "a"}, {"id": "c"}])["id"] == "a"  # no flag -> newest-first
    assert spacelift._most_recent([]) is None


def test_login_command_needs_no_terminal_input():
    import config
    cmd = spacelift.login_command()
    assert cmd[:3] == ["spacectl", "profile", "login"]
    assert cmd[cmd.index("--method") + 1] == "browser"
    assert cmd[cmd.index("--endpoint") + 1] == config.SPACELIFT_ACCOUNT_URL
    assert cmd[-1] == config.SPACELIFT_PROFILE


def test_login_reports_success_failure_and_timeout():
    import subprocess

    class Done:
        def __init__(self, rc, err=""):
            self.returncode, self.stderr, self.stdout = rc, err, ""
    assert spacelift.login(run=lambda *a, **k: Done(0)) == {"ok": True, "error": None}
    bad = spacelift.login(run=lambda *a, **k: Done(1, "boom\nlogin rejected"))
    assert bad == {"ok": False, "error": "login rejected"}

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("spacectl", 1)
    assert "in time" in spacelift.login(run=slow)["error"]

