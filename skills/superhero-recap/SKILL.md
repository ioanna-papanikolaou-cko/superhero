---
name: superhero-recap
description: Use when a superhero is wrapping up their shift (any day) and wants an end-of-week recap - "superhero recap", "superhero resume", "recap my superhero week", "wrap up my shift", "superhero handoff". Drafts a fun comic-book-styled recap message for the team's recap channel covering what they did and what they're leaving open, and hands the leftovers to the next superhero.
---

# Superhero weekly recap

Draft a recap message for the team's recap channel (`config.RECAP_CHANNEL`) that
the superhero reviews, edits, and posts themselves. It is **never sent
automatically** — create an unsent draft and also print the text. The posted
message is the handoff store: next week's `/superhero` reads its leftovers block.

When this runs as the dashboard's `recap` job, `/superhero`'s SKILL.md says how
to start the leftovers from the page's open items and what to post back.

Run everything from the superhero code directory (shared with `/superhero`),
with the same settings exported as `/superhero` does (leave out any that still
show a `${user_config...}` placeholder or are empty):

```bash
cd "${CLAUDE_PLUGIN_ROOT}/skills/superhero"
export SUPERHERO_PROFILE="${user_config.team_profile}"
export SUPERHERO_GITHUB_LOGIN="${user_config.github_login}"
export SUPERHERO_SPACELIFT_PROFILE="${user_config.spacelift_profile}"
```

Team scope is per-team (see `/superhero` step 0). If you run a non-default team,
`export SUPERHERO_PROFILE=<your-team>` first and keep it set, then read the
active channels/org/login from config:

```bash
python3 -c "import config; print('recap:', config.RECAP_CHANNEL); \
  print('org:', config.ORG); print('login:', config.GITHUB_LOGIN); \
  print('alerts:', config.ALERT_CHANNELS); print('questions:', config.QUESTION_CHANNELS)"
```

## 1. Compute the superhero week

The recap covers a fixed **Monday 09:00 → next Monday 09:00** (Europe/London)
week — the week that contains now (running before 09:00 on a Monday still counts
as the week that's ending). Get it from Python:

```bash
python3 -c "from resume import recap_period; from datetime import datetime; s,e=recap_period(datetime.now()); print(s.isoformat(), e.isoformat())"
```

Gather activity and leftovers over `[start, now]` (you can't recap the future).

## 2. "What I did" — superhero work only (over the period)

Report **only superhero duties**, never the user's own feature/development work.
"Me" = the Slack current user and `config.GITHUB_LOGIN`.

- **Bot/agent PRs the user shepherded** — Dependabot and Cerebro PRs in the
  team's repos that the user **reviewed/approved or merged** in the period. Find
  them via `gh search prs --owner <config.ORG> --reviewed-by <login>` (and
  recently-merged bot/Cerebro PRs whose `mergedBy` is the user), then **keep only
  those whose type is `dependabot` or `cerebro`** (use `prs.classify_type` on
  author/title). **Explicitly exclude** PRs the user *authored* as normal
  development — those are not superhero work.
- **Alerts the user responded to** — alert messages in `config.ALERT_CHANNELS`
  (default: `issuing-payment-patterns` / `issuing-payments-alerts`) the user
  replied to or reacted on.
- **Questions the user answered** — threads in `config.QUESTION_CHANNELS`
  (default: `ask-issuing` / `issuing-tech` / `issuing-payments`) the user replied
  in to help.
- **Incidents the user raised.**

Keep what's worth reporting; these become the "what I did" bullets. If in doubt
whether something is superhero work or the user's own project work, leave it out.

## 3. "Leftovers" (over the whole period)

Still-unresolved items as of now, collected over the **whole period** (not the
dashboard's short off-call window):

- Open bot/Cerebro PRs not yet merged — `python3 prs.py` (uses `config.ORG`), or
  the `pr` items in the dashboard's open items. These are only counted, for the
  Bot PR backlog line (step 4); they never go in the Leftovers block.
- Questions still unanswered/partial — judge across the question channels over the period.
- Alerts still unhandled — collect across the alert channels over the period (reuse `slack_triage.py`).

- Unconfirmed drifts — from Spacelift (the dashboard's Drifts section), as `drift` items.
- **Last week's leftovers that are still open.** From the dashboard they arrive
  in its open items. Run on its own, do what the dashboard's Leftovers job does
  (`/superhero` SKILL.md, "Job: leftovers"): find the latest recap, `python3
  resume.py parse` its leftovers, re-check each one and keep the still-open
  ones, then apply this week's Done marks (below). A carried-over note nobody
  mentioned this week must not silently drop out of the handover.

**Never treat Spacelift's drift alerts as alerts** (e.g. "Spacelift drift
detection run was auto-discarded"): drifts are covered by the drift items above,
so those alerts never appear as alert leftovers, handled alerts, or in counts.

**Respect this week's marks**, also when the recap is run on its own (not from
the dashboard): `python3 shift.py marks` prints `{"not_ours": [urls], "done":
[url or note text]}` from the week's saved dashboard data. Never put a
`not_ours` question or a `done` leftover in the leftovers (a `done` item may be
counted under "What I did").

Plus any hand-noted items the user gives you ("waiting on team X", "raised
JIRA ABC-123"). Normalize every leftover to `{"kind": "pr"|"question"|"alert"|"drift"|"note", "text": ..., "url": ...}`
(note has no url). Write them to a temp JSON.

## 4. Build the draft: summarise, don't dump

The recap is read in Slack in under a minute. **Summarise; never paste raw
titles or a link per item when a count will do.** Follow this shape exactly:

```
🦸 *Superhero recap — week of 30 Nov 2026*
_<one line of comic flair, ≤ 12 words>_

*In short:* merged 6 bot PRs, handled 5 alerts, answered 3 questions. Handing over 8 questions, 3 drifts and 15 untouched alerts.

*What I did*
🤖 *6 bot PRs merged*: 4 Dependabot, 2 Cerebro (<url|load-testing>, <url|disputes>, <url|disputes-sftp> +3)
🚨 *5 alerts handled*
• <url|Chargeback report not delivered>: monthly DAG was paused; unpaused, report sent
• <url|Low healthy hosts, ProcessingProfile.API>: false alarm, monitor being tuned
❓ *3 questions answered*: <url|PAN request>, <url|BigQuery access>, <url|Apron whitelist>

📦 *Bot PR backlog:* 73 open (was 81 last recap)

🧩 Leftovers — over to you, next hero:
• ❓ <url|Ashwin: can someone swap the 21–24 Dec shift?>
• 🏗️ <url|Drift: clearing-parser ireland prod (+0 ~1 −0)>
• 🚨 Visa Bifrost: 3 untouched: <url|declines>, <url|disconnections>, <url|echo failures>
```

Rules:

- **Title**: `python3 resume.py title <now-iso>` (it names the Monday the week
  started). Flair: one italic line, nothing more. No "ISSUE #", no ALL CAPS.
- **In short**: one sentence of counts, done then handed over. Always present.
- **What I did**: one line per kind, count first. Link labels are 1–4 words
  (repo name, or the thing in plain words), never the full title. PR lines list
  at most 3 links then `+N`. Alerts handled: at most 5 bullets, each
  `label: outcome` with the outcome ≤ 12 words; more than 5, keep the 5 that
  mattered and end with `+N more`. Questions answered: one line of short links.
  Skip a kind with nothing in it.
- **Bot PR backlog**: one line *above* the Leftovers heading, never inside the
  block. Count it fresh each week from the current open-PR list (step 3); for the "was N" take the number from the last recap's backlog
  line, and drop "(was …)" if it has none. Keeping it out of the block means
  next week's Leftovers parse never carries an old count forward as a note.
- **Leftovers**: build the JSON, then paste `python3 resume.py block <file>`
  verbatim (it orders the kinds, cleans and shortens labels, and next week's
  `/superhero` parses it). Write each `text` yourself, short:
  - question: `Asker: the ask in ≤ 10 words` (no status narrative; the thread has it)
  - drift: `Drift: <short stack name> (+a ~c −d)`
  - alerts nobody touched: **group them**, one item per service or monitor
    family: `{"kind": "alert", "text": "Family: N untouched", "url": <newest>,
    "links": [{"url": ..., "label": "2–3 words"}, ...one per alert]}`. The block
    prints `Family: N untouched: <u1|declines>, <u2|echo failures>, …`, so every
    alert keeps its link and next week each one is re-checked on its own. Aim for
    ≤ 6 alert items whatever the count.
  - PR backlog: not a leftover (see **Bot PR backlog** above), and never one
    item per PR. A carried-over note that is just an old PR count (an older
    recap's `📝 N bot PRs still open`) is dropped, not carried again.
  - carried-over notes older than two recaps: fold into one `note`
    (`Still open since 30 Oct: A, B, C`).

## 5. Draft it (never send)

- Create an **unsent draft** in `config.RECAP_CHANNEL` (default:
  `issuing-payments`) with `slack_send_message_draft`.
- Also print the full message text so the superhero can read/edit/post it.
- Save the text to a file and run `python3 resume.py copy <file>` (macOS): it
  puts the recap on the clipboard as rich text. Slack's message box shows pasted
  `<url|label>` and `*bold*` literally, so pasting this copy (⌘V) is the way to
  get real links and bold if the draft looks wrong.
- Tell them the draft is in that channel (Slack lists it under **Drafts & Sent**),
  unsent, and that a rich-text copy is on the clipboard.
