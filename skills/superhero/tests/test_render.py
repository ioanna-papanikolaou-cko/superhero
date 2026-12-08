from datetime import datetime

import render

render_dashboard, _fmt_ts = render.render_dashboard, render._fmt_ts


def alert_row(title="Elevated declines", channel="payment-patterns", ts="1793450400"):
    return {"title": title, "channel": channel, "ts": ts, "permalink": "http://slack/a"}


def pr_row(**kw):
    base = {"repo": "authorization", "title": "Bump Polly", "url": "http://gh/pr/1",
            "type": "dependabot", "checks": "passing", "approvals": 0, "required": 2,
            "mergeable": "blocked", "team": "scheme", "created": "2026-10-28T09:00:00Z",
            "updated": "2026-10-31T12:00:00Z"}
    base.update(kw)
    return base


def q_row(verdict="unanswered", channel="ask-issuing", text="Can we backdate?", ts="1793450400"):
    return {"verdict": verdict, "channel": channel, "text": text, "permalink": "http://slack/q",
            "ts": ts}


def model(alerts=1, prs=1, questions=1, alerts_error=None, prs_error=None, questions_error=None,
          pr_rows=None, q_rows=None):
    return {
        "window": {"start": "2026-10-30T17:00:00+00:00", "end": "2026-11-02T09:00:00+00:00"},
        "alerts": {"rows": [alert_row() for _ in range(alerts)], "error": alerts_error},
        "prs": {"rows": pr_rows if pr_rows is not None else [pr_row() for _ in range(prs)],
                "error": prs_error},
        "questions": {"rows": q_rows if q_rows is not None else [q_row() for _ in range(questions)],
                      "error": questions_error},
    }


def test_renders_three_section_headers():
    html = render_dashboard(model())
    for s in ["Unhandled alerts", "Open PRs", "Questions needing attention"]:
        assert s in html


def test_counts_in_top_bar():
    html = render_dashboard(model(alerts=7, prs=12, questions=3))
    assert ">7<" in html and ">12<" in html and ">3<" in html


def test_pr_data_embedded_as_json_with_team_and_dates():
    html = render_dashboard(model(pr_rows=[pr_row(type="cerebro", approvals=1, required=2,
                                                   team="processing")]))
    # the interactive table is built client-side from embedded JSON
    assert "window.__PRS__" in html
    assert '"team": "processing"' in html or '"team":"processing"' in html
    assert "cerebro" in html and "2026-10-28T09:00:00Z" in html


def test_pr_filter_sort_pagination_controls_present():
    html = render_dashboard(model(pr_rows=[pr_row()]))
    for el_id in ["pr-f-team", "pr-f-type", "pr-f-merge", "pr-f-age",
                  "pr-sort", "pr-page-size", "pr-prev", "pr-next", "pr-tbody", "pr-page-info"]:
        assert f'id="{el_id}"' in html, el_id
    # filter options derived from the data
    assert 'value="scheme"' in html and 'value="dependabot"' in html and 'value="blocked"' in html


def test_pr_empty_renders_nothing_state():
    html = render_dashboard(model(prs=0))
    assert "No open PRs in the owned repos." in html and "window.__PRS__" not in html


def test_links_to_pr_sources_available_in_data():
    html = render_dashboard(model(pr_rows=[pr_row(url="https://github.com/cko-issuing/x/pull/1")]))
    assert "https://github.com/cko-issuing/x/pull/1" in html


def test_empty_sections_render_nothing_state_without_error():
    html = render_dashboard(model(alerts=0, prs=0, questions=0))
    assert html.count('class="section is-quiet"') == 3  # one quiet line per empty section
    assert 'class="err"' not in html


def test_section_error_renders_banner():
    html = render_dashboard(model(alerts_error="channel not accessible"))
    assert "channel not accessible" in html


def test_pr_error_renders_banner_not_table():
    html = render_dashboard(model(prs_error="PR gather failed: gh auth required"))
    assert "PR gather failed: gh auth required" in html and "window.__PRS__" not in html


def test_auth_banner_gets_copy_login_button():
    html = render_dashboard(model(prs_error="GitHub auth expired — run `gh auth login`, then hit Refresh"))
    assert 'class="reconnect-btn"' in html
    assert 'data-cmd="gh auth login"' in html
    assert "Copy login command" in html
    assert "superheroCopyCmd" in html  # the copy handler is on the page


def test_non_auth_error_has_no_copy_button():
    html = render_dashboard(model(prs_error="PR gather failed: connection reset"))
    # scope to the rendered banner — the copy JS also mentions reconnect-btn as a string
    i = html.index("PR gather failed: connection reset")
    banner = html[i:html.index("</div>", i)]
    assert "reconnect-btn" not in banner and "<button" not in banner


def test_spacelift_auth_banner_command_is_copyable():
    m = model()
    m["drifts"] = {"rows": [], "error": "Spacelift auth expired — run `spacectl profile login me`, then hit Refresh"}
    html = render_dashboard(m)
    assert 'data-cmd="spacectl profile login me"' in html and 'class="reconnect-btn"' in html


def test_refresh_js_rebuilds_banner_with_button():
    m = model(pr_rows=[pr_row()])
    m["served"] = True
    html = render_dashboard(m)
    # refresh rebuilds error banners through the shared JS helper, not plain text
    assert "superheroErrBanner" in html


def test_dynamic_text_is_escaped():
    html = render_dashboard(model(q_rows=[q_row(text="A <script>alert(1)</script> question")]))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_leftovers_section_renders_with_the_other_slack_sections():
    m = model()
    m["leftovers"] = {"rows": [{"kind": "pr", "text": "Bump X", "url": "https://gh/1"}], "error": None}
    html = render_dashboard(m)
    assert "Leftovers from last week" in html
    # Slack-judged sections first (alerts, questions, leftovers), then the live ones
    assert (html.index('id="sec-alerts"') < html.index('id="sec-questions"')
            < html.index('id="sec-leftovers"') < html.index('id="sec-prs"'))
    assert 'href="https://gh/1"' in html


def test_leftovers_note_renders_without_link():
    m = model()
    m["leftovers"] = {"rows": [{"kind": "note", "text": "waiting on X", "url": ""}], "error": None}
    html = render_dashboard(m)
    assert "waiting on X" in html


def test_no_leftovers_key_omits_section():
    html = render_dashboard(model())  # model() has no "leftovers"
    assert "Leftovers from last week" not in html


def test_drifts_section_renders_with_link():
    m = model()
    m["drifts"] = {"rows": [{"stack": "payments-x:prod", "state": "UNCONFIRMED",
                             "since": "2026-11-01T09:00:00+00:00", "url": "https://sl/stack/x"}],
                   "error": None}
    html = render_dashboard(m)
    assert "Drifts awaiting deployment" in html and 'href="https://sl/stack/x"' in html


def test_spacelift_section_error_renders_banner():
    m = model()
    m["drifts"] = {"rows": [], "error": "Spacelift auth expired — run spacectl profile login me"}
    html = render_dashboard(m)
    assert "Spacelift auth expired" in html


def test_absent_spacelift_keys_omit_sections():
    html = render_dashboard(model())
    assert "Drifts awaiting deployment" not in html


def test_terraform_deployments_section_is_gone():
    m = model()
    m["deployments"] = {"rows": [{"stack": "x", "status": "applied", "when": "", "trigger": "",
                                  "url": "https://sl/stack/x/run/1"}], "error": None}
    assert "Terraform deployments" not in render_dashboard(m)


def test_served_adds_refresh_button_stamp_and_js():
    m = model()
    m["served"] = True
    html = render_dashboard(m)
    for el in ['id="refresh-btn"', 'id="refresh-stamp"', 'id="pr-controls-wrap"']:
        assert el in html, el
    assert "/refresh" in html  # the refresh JS calls the endpoint
    assert "as of the initial run" not in html  # each Slack section carries its own stamp instead


def test_not_served_has_no_refresh_markup():
    html = render_dashboard(model())  # no "served"
    assert 'id="refresh-btn"' not in html and "/refresh" not in html


def test_served_enables_merge_button_markup():
    m = model(pr_rows=[pr_row(mergeable="ready")])
    m["served"] = True
    html = render_dashboard(m)
    # the merge button and its POST target ship in the served page
    assert "window.__SERVED__ = true" in html
    assert "merge-btn" in html and "/merge" in html


def test_not_served_marks_served_false_so_no_merge_button():
    html = render_dashboard(model(pr_rows=[pr_row(mergeable="ready")]))  # no "served"
    assert "window.__SERVED__ = false" in html


def test_served_pr_section_always_has_scaffolding_when_empty():
    m = model(prs=0)
    m["served"] = True
    html = render_dashboard(m)
    # so a refresh can populate PRs even if the initial render was empty
    assert 'id="pr-controls-wrap"' in html and 'id="pr-tbody"' in html and "__superheroPR" in html


def test_served_pr_error_shows_but_keeps_scaffolding():
    m = model()
    m["served"] = True
    m["prs"] = {"rows": [], "error": "PR gather failed: boom"}
    html = render_dashboard(m)
    assert "PR gather failed: boom" in html and 'id="pr-tbody"' in html


def _await_row(repo="authorization", title="Bump x", url="https://gh/9", approvals=1, required=2):
    return {"repo": repo, "title": title, "url": url, "approvals": approvals, "required": required}


def test_await_section_renders_with_rows():
    m = model()
    m["await_second"] = {"rows": [_await_row()]}
    html = render_dashboard(m)
    assert "Awaiting a second reviewer" in html and 'id="await-2nd-body"' in html
    assert 'href="https://gh/9"' in html
    assert html.index("Open PRs</span>") < html.index("Awaiting a second reviewer")


def test_await_section_empty_state_hides_nudge_button():
    m = model()
    m["await_second"] = {"rows": []}
    m["served"] = True
    html = render_dashboard(m)
    # button stays in the DOM (so a later refresh can show it) but hidden when empty
    assert "No one is waiting on a second review." in html
    assert 'id="nudge-btn"' in html and "hidden" in html.split('id="nudge-btn"')[1][:40]


def test_served_nudge_copies_without_a_modal():
    m = model()
    m["await_second"] = {"rows": [_await_row()]}
    m["served"] = True
    html = render_dashboard(m)
    assert 'id="nudge-btn"' in html and 'id="nudge-text"' in html
    assert 'id="nudge-modal"' not in html  # the button copies straight to the clipboard
    assert "second reviewer" in html  # the nudge message body


def test_hidden_attribute_wins_over_button_display():
    # .btn sets display:inline-flex, so [hidden] needs its own rule to actually hide
    html = render_dashboard(model())
    assert "[hidden]{display:none !important;}" in html


def test_absent_await_key_omits_section():
    html = render_dashboard(model())
    assert "Awaiting your 2nd reviewer" not in html


def test_dark_mode_styles_present():
    assert "prefers-color-scheme: dark" in render_dashboard(model())


def test_links_open_in_new_tab_via_base_target():
    # A single <base target="_blank"> in the head makes every outbound link
    # open in a new tab without per-anchor target attributes.
    html = render_dashboard(model())
    head = html.split("</head>", 1)[0]
    assert '<base target="_blank">' in head


def test_superhero_favicon_in_head():
    head = render_dashboard(model()).split("</head>", 1)[0]
    # the butler emblem, inline as an SVG data URI so the page stays one file
    assert '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,' in head


def test_theme_toggle_button_and_script_present():
    html = render_dashboard(model())
    assert 'id="theme-btn"' in html
    # explicit data-theme override + persistence drive the dark/light switch
    assert "data-theme" in html and "superhero-theme" in html


def test_verdict_badges_present():
    html = render_dashboard(model(q_rows=[q_row(verdict="partial")]))
    assert "partial" in html


def test_alert_row_shows_date():
    html = render_dashboard(model(pr_rows=[], alerts=1))
    assert _fmt_ts("1793450400") in html and _fmt_ts("1793450400") != ""


def _alerts_section(html):
    i = html.index('id="sec-alerts"')
    return html[i:html.index('id="sec-prs"', i)]


def _questions_section(html):
    i = html.index('id="sec-questions"')
    return html[i:]


def test_alerts_render_as_aligned_table():
    html = render_dashboard(model(alerts=1, pr_rows=[]))
    sec = _alerts_section(html)
    assert 'class="table-wrap"' in sec
    assert "<th>When</th><th>Alert</th><th>Channel</th>" in sec


def test_questions_render_as_aligned_table():
    html = render_dashboard(model(questions=1))
    sec = _questions_section(html)
    assert 'class="table-wrap"' in sec
    assert "<th>Verdict</th><th>When</th><th>Question</th><th>Channel</th>" in sec


def test_alerts_sorted_newest_first():
    older = alert_row(title="OLDER", ts="1793450400")
    newer = alert_row(title="NEWER", ts="1793690000")
    # pass them oldest-first to prove the renderer reorders
    m = model()
    m["alerts"] = {"rows": [older, newer], "error": None}
    html = render_dashboard(m)
    assert html.index("NEWER") < html.index("OLDER")


def test_questions_sorted_newest_first():
    older = q_row(text="OLDER q", ts="1793450400")
    newer = q_row(text="NEWER q", ts="1793690000")
    html = render_dashboard(model(q_rows=[older, newer]))
    assert html.index("NEWER q") < html.index("OLDER q")


def test_question_row_shows_date():
    html = render_dashboard(model(q_rows=[q_row(ts="1793450400")]))
    assert _fmt_ts("1793450400") in html


def test_fmt_ts_handles_junk_and_epoch():
    assert _fmt_ts("") == ""
    assert _fmt_ts("not-a-number") == ""
    out = _fmt_ts("1793450400")
    assert ":" in out and out != ""


# --- UX improvements -------------------------------------------------------

def test_side_nav_links_to_each_section_with_its_count():
    html = render_dashboard(model(alerts=3))
    assert '<nav class="side"' in html
    assert 'href="#sec-alerts"' in html and 'href="#sec-prs"' in html and 'href="#sec-questions"' in html
    assert 'id="sec-alerts"' in html and 'id="sec-questions"' in html
    assert 'id="nav-n-alerts" data-state="done">3<' in html


def test_nav_count_states():
    cool = render_dashboard(model(alerts=0, questions=0, prs=1))
    assert 'id="nav-n-alerts" data-state="zero">0<' in cool  # zero is muted, not alarming
    bad = render_dashboard(model(alerts_error="channel not accessible"))
    assert 'id="nav-n-alerts" data-state="error">!<' in bad


def test_await_and_drift_count_tiles_present_when_sections_exist():
    m = model()
    m["await_second"] = {"rows": [_await_row()]}
    m["drifts"] = {"rows": [], "error": None}
    html = render_dashboard(m)
    assert 'href="#sec-await"' in html and 'href="#sec-drifts"' in html


def test_topbar_is_sticky():
    assert "position:sticky" in render_dashboard(model())


def test_empty_section_collapses_to_one_line():
    html = render_dashboard(model(alerts=0, prs=1, questions=1))
    # the empty alerts section renders as a compact single line, not a full block
    assert 'class="section is-quiet"' in html
    assert "Unhandled alerts" in html  # title still shown
    assert "All quiet. Not one alarm." in html and 'class="says"' in html


def test_pr_table_uses_one_status_vocabulary():
    html = render_dashboard(model(pr_rows=[pr_row(mergeable="ready", checks="passing")]))
    # checks and mergeability both render as dot + word (built in the JS)
    assert "st(r.checks, checkTone[r.checks])" in html
    assert "st(r.mergeable, mergeTone[r.mergeable])" in html
    assert ".st-ok::before" in html


def test_pr_table_shows_relative_opened_time():
    html = render_dashboard(model(pr_rows=[pr_row()]))
    assert "function rel(" in html and "ago" in html


def test_pr_filters_are_toggle_chips_with_a_clear_button():
    html = render_dashboard(model(pr_rows=[pr_row()]))
    assert 'id="pr-clear"' in html
    assert '<label class="chip"><input type="checkbox" name="type" value="dependabot">' in html
    assert ".chip input:checked+span" in html


def test_pr_table_wrapped_for_horizontal_scroll_on_mobile():
    html = render_dashboard(model(pr_rows=[pr_row()]))
    assert 'class="table-wrap"' in html
    assert "@media(max-width:860px)" in html


def test_served_refresh_dims_sections_while_loading():
    m = model()
    m["served"] = True
    html = render_dashboard(m)
    assert "is-refreshing" in html


def test_keyboard_shortcuts_script_present():
    html = render_dashboard(model())
    assert "keydown" in html and "refresh-btn" in html


# --- collapsible sections --------------------------------------------------

def test_sections_are_collapsible_details_open_by_default():
    html = render_dashboard(model())
    # non-empty sections render as a native <details> (open by default) with a key
    assert '<details class="section"' in html
    assert 'data-key="prs"' in html and 'data-key="alerts"' in html
    # open attribute present so nothing is hidden on first load
    i = html.find('id="sec-prs"')
    assert " open" in html[i - 40:i + 40]


def test_section_summary_shows_count_and_breakdown():
    html = render_dashboard(model(pr_rows=[
        pr_row(mergeable="ready", checks="passing"),
        pr_row(mergeable="blocked", checks="failing"),
    ]))
    # PR chip summarises the whole section: total · ready · failing
    assert "2 open · 1 ready · 1 failing" in html


def test_questions_chip_counts_unanswered():
    html = render_dashboard(model(q_rows=[q_row(verdict="unanswered"), q_row(verdict="answered")]))
    assert "2 questions · 1 unanswered" in html


def test_collapse_state_persisted_in_localstorage():
    html = render_dashboard(model())
    assert "superhero-sec-" in html and "localStorage" in html


def test_count_tile_click_opens_collapsed_section():
    html = render_dashboard(model())
    # the details JS opens a <details> target when a count tile is clicked / hash changes
    assert "hashchange" in html and "el.open = true" in html


def test_every_section_shares_one_header_shape():
    # empty, filled and live sections all use the same caption-title header
    html = render_dashboard(model(alerts=0, prs=1, questions=1))
    assert html.count('<summary><h2 class="se-title comic" title="') == 3
    assert 'class="hint"' not in html  # the description lives in the hover tooltip only
    i = html.find('id="sec-alerts"')
    assert 'class="section is-quiet"' in html[i - 40:i + 40]


def _epoch(iso):
    return str(datetime.fromisoformat(iso).timestamp())


def _split_model(**kw):
    # fresh cutoff is the previous off-call; weekend start reaches further back
    fresh_iso = "2026-11-03T17:00:00+00:00"
    old_ts = _epoch("2026-10-31T10:00:00+00:00")   # during the weekend → old
    fresh_ts = _epoch("2026-11-04T08:00:00+00:00")  # since last off-call → fresh
    m = model(**kw)
    m["window"]["fresh_start"] = fresh_iso
    m["alerts"] = {"rows": [alert_row(title="OLD alert", ts=old_ts),
                            alert_row(title="FRESH alert", ts=fresh_ts)], "error": None}
    m["questions"] = {"rows": [q_row(text="OLD q", ts=old_ts),
                               q_row(text="FRESH q", ts=fresh_ts)], "error": None}
    return m


def test_old_items_land_under_the_divider():
    html = render_dashboard(_split_model())
    # questions: fresh item before the divider, old item after it
    div = html.index("Before the last off-call")
    assert html.index("FRESH q") < div < html.index("OLD q")
    # alerts: the older ones fold behind a toggle, in their own hidden group
    tog = html.index("1 from before the last off-call")
    assert html.index("FRESH alert") < tog < html.index("OLD alert")
    assert '<tbody id="aged-alerts" class="aged-body" hidden>' in html
    assert 'class="aged"' in html


def test_section_chip_notes_earlier_count():
    html = render_dashboard(_split_model())
    # one old alert, one old question → chips get a "· 1 earlier" suffix
    assert "1 new · 1 earlier" in html                   # alerts chip leads with the new ones
    assert "2 questions · 2 unanswered · 1 earlier" in html  # questions chip keeps its own suffix


def test_only_old_rows_get_one_note_and_no_divider():
    old_ts = _epoch("2026-10-31T10:00:00+00:00")
    m = model()
    m["window"]["fresh_start"] = "2026-11-03T17:00:00+00:00"
    m["alerts"] = {"rows": [alert_row(title="OLD only", ts=old_ts)], "error": None}
    html = render_dashboard(m)
    assert "It is from before the last off-call." in html
    assert "Nothing new since the last off-call." not in html and 'class="age-row"' not in html
    assert "OLD only" in html and ">1 earlier<" in html


def test_no_fresh_start_keeps_everything_fresh():
    # a model without fresh_start (older runs) renders no divider
    html = render_dashboard(_split_model())  # sanity: divider present with fresh_start
    assert "Before the last off-call" in html
    m = _split_model()
    del m["window"]["fresh_start"]
    html2 = render_dashboard(m)
    assert "Before the last off-call" not in html2
    assert "OLD alert" in html2 and "FRESH alert" in html2


def test_pr_section_summary_has_live_sync_id():
    m = model(pr_rows=[pr_row()])
    m["served"] = True
    html = render_dashboard(m)
    # served PR chip is kept in sync by JS over the full dataset
    assert 'id="pr-sum"' in html and "getElementById('pr-sum')" in html


def test_expand_collapse_is_animated_and_respects_reduced_motion():
    html = render_dashboard(model())
    # the section body is animated (Web Animations API) rather than snapping open
    assert "body.animate(" in html
    # and users who prefer reduced motion get the native instant toggle
    assert "prefers-reduced-motion" in html


def test_topbar_buttons_have_hover_transition():
    m = model()
    m["served"] = True
    html = render_dashboard(m)
    # every button shares one class, fades on hover, and carries no inline colours
    assert ".btn:hover{" in html and "transition:background" in html
    assert 'id="refresh-btn" class="btn"' in html
    assert 'id="theme-btn" class="btn btn-icon"' in html


def test_mergeable_badge_and_merge_button_do_not_collide():
    # badge + Merge button share a flex cell with a gap so they can't overlap
    html = render_dashboard(model(pr_rows=[pr_row(mergeable="ready")]))
    assert 'class="merge-cell"' in html
    assert ".merge-cell{display:inline-flex" in html


# ---------- on-demand Claude sections ----------

job_section_html, metrics_body, nav_counts = render.job_section_html, render.metrics_body, render.nav_counts


def _served(**kw):
    m = {"window": {"start": "2026-10-30T17:00:00+00:00", "end": "2026-11-02T09:00:00+00:00"},
         "served": True, "jobs": {}, "listening": True}
    m.update(kw)
    return m


def test_served_page_opens_with_claude_sections_unchecked():
    html = render_dashboard(_served())
    # Alfred asks once (all three, or just one); the unchecked sections wait out of sight
    assert 'data-job="slack" data-act="run"' in html
    for key in ("alerts", "questions", "leftovers"):
        assert f'data-job="{key}" data-act="run" title="I&#x27;ll ' in html
        assert f'<div id="sec-{key}" class="section is-unchecked" hidden></div>' in html
    # live sections show a loading state and the page asks /refresh for them on load
    assert "window.__LIVE_LOADED__ = false" in html and 'aria-busy="true"' in html


def test_unchecked_claude_section_has_no_count_in_nav():
    counts = nav_counts(_served())
    assert counts["alerts"] == {"n": "", "state": "idle"}
    assert counts["prs"]["state"] == "busy"  # still loading from gh


def test_running_job_shows_progress_and_cancel():
    html = job_section_html("alerts", _served(jobs={"alerts": {"status": "running"}}))
    assert "On it" in html
    assert 'data-job="alerts" data-act="cancel"' in html
    assert 'data-act="run"' not in html


def test_queued_job_without_a_listener_says_how_to_recover():
    html = job_section_html("questions", _served(jobs={"questions": {"status": "queued"}},
                                                 listening=False))
    assert "No Claude session is listening" in html and "/superhero" in html


def test_done_job_shows_rows_stamp_and_recheck():
    m = _served(alerts={"rows": [alert_row()], "error": None},
                jobs={"alerts": {"status": "done", "stamp": "09:41"}})
    html = job_section_html("alerts", m)
    assert "Elevated declines" in html and "checked 09:41" in html
    assert 'data-act="run">Re-check</button>' in html


def test_recheck_keeps_previous_rows_dimmed():
    m = _served(alerts={"rows": [alert_row()], "error": None},
                jobs={"alerts": {"status": "running", "stamp": "09:41"}})
    html = job_section_html("alerts", m)
    assert "Elevated declines" in html and "is-refreshing" in html


def test_failed_job_shows_error_and_retry():
    html = job_section_html("alerts", _served(jobs={"alerts": {"status": "error", "error": "Slack down"}}))
    assert 'class="err"' in html and "Slack down" in html and "Try again" in html


def test_leftovers_note_replaces_empty_message():
    m = _served(leftovers={"rows": [], "error": None, "note": "no recap in the last 35 days"},
                jobs={"leftovers": {"status": "done", "stamp": "10:00"}})
    assert "no recap in the last 35 days" in job_section_html("leftovers", m)


def test_static_page_has_no_job_buttons_or_metrics():
    html = render_dashboard(model())
    assert "data-job=" not in html and 'href="#metrics"' not in html


# ---------- metrics view ----------

def _slack_month(total=600):
    return {"alerts": {"total": total, "per_day": 20.0, "by_source": {"Datadog": total}, "triggered": 10,
                       "warnings": 5, "out_of_hours_pct": 50, "human_reaction_pct": 20,
                       "no_human_signal_pct": 80, "with_thread": 1, "acknowledged": 1,
                       "busiest_day": {"date": "2026-08-16", "alerts": 303}, "top_monitors": []},
            "questions": {"posts": 100, "askers": 30, "median_replies": 5, "no_replies": 4},
            "days_without_messages": {}}


def test_metrics_are_not_loaded_until_asked():
    html = render_dashboard(_served())
    assert 'href="#metrics"' in html
    body = metrics_body(_served())
    assert 'data-job="metrics" data-act="run"' in body and "Load metrics" in body
    assert "<table" not in body


def test_metrics_progress_while_loading():
    m = _served(jobs={"metrics": {"status": "running"}},
                metrics={"months": 6, "prs": {"status": "running", "done": 2, "total": 6, "data": {}}})
    body = metrics_body(m)
    assert "2 of 6 months" in body and "Slack: Claude is on it" in body
    assert 'data-act="cancel"' in body


def test_metrics_render_tables_when_done():
    prs_data = {"2026-08": {"dependabot": {"opened": 300, "merged": 150, "median_days_to_merge": 4.0, "repos": 9},
                            "cerebro": {"opened": 30, "merged": 15, "median_days_to_merge": 2.0, "repos": 3}}}
    m = _served(jobs={"metrics": {"status": "done", "stamp": "11:00"}},
                metrics={"months": 6, "prs": {"status": "done", "data": prs_data},
                         "slack": {"slack": {"2026-08": _slack_month()}, "unfinished_pages": []}})
    body = metrics_body(m)
    assert "600 alerts a month on average" in body and "16 Aug" in body
    assert "330 bot PRs opened and 165 merged in the period." in body and "%)" not in body
    assert "Aug 2026" in body and "loaded 11:00" in body and "Reload" in body


def test_masthead_carries_the_superhero_identity():
    html = render_dashboard(model())
    assert 'class="wordmark comic">Superhero</span>' in html
    assert "@font-face{font-family:\"Bangers\"" in html  # display face embedded, page stays one file
    assert 'aria-label="The butler"' in html  # the butler emblem


def test_spacelift_auth_banner_offers_one_click_sign_in_when_served():
    m = model()
    m["served"] = True
    m["drifts"] = {"rows": [], "error": "Spacelift auth expired — run `spacectl profile login me`, then hit Refresh"}
    html = render_dashboard(m)
    assert 'data-login="spacelift">Sign in to Spacelift</button>' in html
    assert "/login/spacelift" in html and "<body data-view=\"shift\" data-served>" in html
    # a GitHub auth banner keeps only the copy button: gh's login needs the terminal
    gh = render_dashboard(model(prs_error="GitHub auth expired — run `gh auth login`, then hit Refresh"))
    assert gh.count('data-login="spacelift"') == 1  # only the JS template, no rendered button



def test_pr_filter_chips_show_counts_and_age_buckets():
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    rows = [pr_row(), pr_row()]
    rows[0]["created"] = (now - timedelta(days=2)).isoformat()
    rows[1]["created"] = (now - timedelta(days=60)).isoformat()
    html = render.pr_controls_html(rows)
    assert 'name="age" value="week"><span>under a week<b>1</b>' in html
    assert 'value="month"><span>over a month<b>1</b>' in html
    assert 'value="weeks"' not in html  # no PR in that bucket, no chip
    assert 'type="date"' not in html


def test_conflicts_are_amber_and_only_failing_gets_red():
    assert "conflicts:'warn'" in render._PR_JS and "row-warn" in render._PR_JS


def test_only_http_links_are_clickable():
    assert render._href("https://x.slack.com/archives/C1/p1") == "https://x.slack.com/archives/C1/p1"
    assert render._href("javascript:alert(1)") == "" and render._href("data:text/html,x") == ""
    html = render._leftovers_body([{"kind": "note", "text": "evil", "url": "javascript:alert(1)"}])
    assert "javascript:" not in html and "<span>evil</span>" in html
    assert "SAFE_URL.test(first.url)" in render._PR_JS


def test_only_spacelift_drift_notices_are_dropped():
    assert render.is_spacelift_drift({"title": "A Spacelift drift detection run was auto-discarded"})
    assert render.is_spacelift_drift({"title": ":warning: Spacelift has auto discarded an unconfirmed run"})
    assert not render.is_spacelift_drift({"title": "Spacelift worker pool down"})


def test_unreadable_stacks_are_named_not_hidden():
    html = render.drifts_body([], ["payments-rds-prod"])
    assert "Couldn't check 1 unconfirmed stack" in html and "No drift" not in html


def test_alfred_and_nav_count_new_alerts_only():
    m = _split_model()
    html = render.alfred_html(m)
    assert "1 new alert nobody has touched" in html and "1 older</a> still open" in html
    assert render.nav_counts(m)["alerts"] == {"n": "1", "state": "done"}
    # nothing new: the badge shows the older count, muted
    m["alerts"]["rows"] = m["alerts"]["rows"][:1]
    assert render.nav_counts(m)["alerts"] == {"n": "1", "state": "old"}
    assert "no new alerts" in render.alfred_html(m)


def test_repeated_alerts_fold_into_one_row():
    rows = [{**alert_row(title=t, ts=ts), "permalink": u} for t, ts, u in (
        ("Monte Carlo: clearing vs dispute (110x rows)", "300", "https://x/3"),
        ("Monte Carlo: clearing vs dispute (12x rows)", "200", "https://x/2"),
        ("Reconciler stalled", "100", "https://x/1"))]
    groups = render.group_alerts(rows)
    assert [len(g) for g in groups] == [2, 1]
    cells = render._alert_cells(groups[0])
    assert "2 times, first" in cells and 'href="https://x/2" data-item' in cells


def test_leftovers_already_listed_elsewhere_are_marked_not_counted():
    m = model(questions=1)
    q = m["questions"]["rows"][0]
    m["leftovers"] = {"rows": [{"kind": "question", "text": "same q", "url": q["permalink"]},
                               {"kind": "note", "text": "just a note", "url": ""}], "error": None}
    assert len(render.leftovers_elsewhere(m)) == 1
    assert render.nav_counts(m)["leftovers"]["n"] == "1"
    html = render_dashboard(m)
    assert "also in Questions" in html and "1 open · 1 listed elsewhere" in html


def test_pr_controls_offer_a_checks_filter_and_needs_you_sort():
    rows = [pr_row(checks="failing"), pr_row(checks="passing")]
    html = render.pr_controls_html(rows)
    assert 'name="checks" value="failing"' in html
    assert html.index('value="action"') < html.index('value="mergeable"')


def test_alfred_failing_link_turns_on_the_filter():
    m = model(prs=1)
    m["prs"]["rows"][0]["checks"] = "failing"
    assert 'data-pr-filter="checks:failing"' in render.alfred_html(m)
