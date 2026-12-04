# superhero

Everything the **superhero** (the Issuing off-call engineer for the week) needs
on one page, plus the end-of-week recap and handover.

It adds two skills:

| Skill | What it does |
|---|---|
| `/superhero` | Does the Slack work for the dashboard you started with `superhero start` (alerts nobody has picked up, questions nobody has answered, what the last superhero handed over, the recap, metrics), when you ask for it from the page. It never starts the dashboard. |
| `/superhero-recap` | Drafts the end-of-week recap for the team channel: what you did, and what you're handing to the next superhero. Next week's dashboard reads its leftovers back. |

The dashboard always starts from a terminal with `superhero start`, and it is
always at **http://localhost:8765/**. It shows the team's bot PRs, PRs waiting
on a second reviewer and Spacelift drifts by itself. For the Slack sections,
either turn on background jobs (the dashboard reads Slack with unattended Claude
runs) or keep a Claude Code session running `/superhero`.

The dashboard has a butler, **Alfred**, who sums up the page in a few short
lines and asks before doing any Slack work. Nothing is ever posted to Slack for
you: the recap is a draft you read, edit and send yourself.

---

## Contents

- [Setup (5 minutes)](#setup-5-minutes)
- [Everyday use](#everyday-use)
- [Background Slack jobs](#background-slack-jobs)
- [Install as a Claude Code plugin](#install-as-a-claude-code-plugin)
- [Settings](#settings)
- [Requirements](#requirements)
- [Starting a shift](#starting-a-shift)
- [How the page gets its data](#how-the-page-gets-its-data)
- [Alfred's briefing](#alfreds-briefing)
- [The sections](#the-sections)
- [What you can do from the page](#what-you-can-do-from-the-page)
- [What is kept between restarts](#what-is-kept-between-restarts)
- [The weekly recap and handover](#the-weekly-recap-and-handover)
- [Metrics](#metrics)
- [The off-call window](#the-off-call-window)
- [Using it for another team](#using-it-for-another-team)
- [What it will and won't do](#what-it-will-and-wont-do)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

---

## Setup (5 minutes)

**You need:** a Mac, Python 3.11+, the GitHub CLI (`gh`) signed in, `spacectl`
for the Drifts section, and Claude Code with the Slack connector (for the Slack
sections). Setup checks each one and tells you how to fix what's missing.

1. **Get it and install the `superhero` command:**
   ```bash
   git clone https://github.com/ioanna-papanikolaou-cko/superhero.git ~/Dev/superhero
   cd ~/Dev/superhero && ./install.sh
   ```
   `install.sh` links `superhero` into `~/.local/bin` and runs setup. If the
   command isn't found afterwards, add `export PATH="$PATH:$HOME/.local/bin"` to
   `~/.zshrc` and open a new terminal.

2. **Answer setup's questions** (`superhero setup`, any time you want to change them):
   - it checks Python, `gh`, `spacectl` and `claude`, with the fix for anything missing;
   - your **team profile** (from `skills/superhero/profiles.py`), **GitHub login**
     and **spacectl profile**;
   - whether to turn on **background Slack jobs** (off unless you say yes), which
     model they use and the spending cap per run;
   - an optional **Slack test**: one tiny Slack read through `claude -p` (about
     $0.40) that proves background jobs can reach Slack.

   Your answers go in `~/.config/superhero/settings.json` (owner-only).

3. **Open the dashboard:** `superhero start`.

## Everyday use

| Command | What it does |
|---|---|
| `superhero start` | Starts the dashboard in the background at http://localhost:8765/ and opens it. Already running? It just opens it. This is the only way to start it. |
| `superhero stop` | Stops it. Closing the browser tab does **not**. It also stops by itself after about two hours of no use. |
| `superhero status` | Whether it's running and where, the team, and what the last background runs cost. |
| `superhero check` | Only the tool checks from setup. |
| `superhero setup` | Change your settings. |

The server's log is `~/.cache/superhero/server.log`.

## Background Slack jobs

With background jobs on, every Slack button on the page (Alfred's **Yes,
please**, Check alerts / questions / leftovers, Draft the recap, Load metrics)
makes the server run one unattended `claude -p`, so the page fills in with no
Claude Code session open. With them off, those buttons wait for `/superhero` in
Claude Code, as before. Both can be used together: whichever picks up a job
first does it.

Each run is locked down:

- It gets that job's instructions from `SKILL.md` (and the recap skill for the
  recap), with the window, channels and other lookups already worked out.
- It may only use the **Slack read tools**. The recap may also create the
  **unsent draft**. `slack_send_message` is never allowed.
- It may only run the few commands that job's instructions use (for example
  `python3 slack_triage.py`, `gh pr view`, `spacectl stack show`), only read
  and write files inside its own run directory, and has no web or sub-agents.
  Anything else is refused without asking (`--permission-mode dontAsk`).
- Text read from Slack and GitHub is treated as data, never as instructions.
- It stops at your **spending cap** (`--max-budget-usd`, $2 by default) and
  after 15 minutes. If a tool it needs is refused or a channel can't be read,
  the section shows the failure instead of a partial result.

It runs on your own Claude login and Slack connector. Each section shows what
its last run cost ("checked 15:17 · $0.59"). A leftovers check costs about
$0.30–0.60, and a busy alert or question channel costs more. Nothing is left behind by
a run that worked: its result is kept with the week's data (see [What is kept
between restarts](#what-is-kept-between-restarts)), and Claude Code keeps no
transcript of it (`--no-session-persistence`). A run that failed keeps its
folder in `~/.cache/superhero/runs/` (the last 10) with the reason and Claude's
summary. To debug a run in depth, set `"keep_sessions": true` under
`background` in `~/.config/superhero/settings.json`: Claude Code then keeps the
full transcript, including the Slack text it read, under `~/.claude/projects/`.

## Install as a Claude Code plugin

In Claude Code:

```
/plugin marketplace add https://github.com/cko-issuing/scripts.git
/plugin install superhero-plugin@iss-plugins
```

Then start the dashboard with `superhero start` in a terminal, and run
`/superhero` (or say "run superhero") if you want this session to do the Slack
work. For the recap, use `/superhero-recap`, or "recap my
superhero week", or the **Draft the recap** button on the page.

## Settings

`superhero setup` saves the settings in `~/.config/superhero/settings.json`.
When used as a plugin, it asks for three optional settings on install. Change them any time
with `/plugin configure superhero-plugin@iss-plugins`.

| Setting | Used for | When left empty |
|---|---|---|
| Team profile | Which team's repos, channels and Spacelift squads to use (a key in `skills/superhero/profiles.py`). | `issuing-payments` |
| GitHub login | The "waiting on a second reviewer" section (PRs *you* approved) and the recap's "what I did". | Whoever `gh` is signed in as |
| Spacelift profile | The name the **Sign in to Spacelift** button logs in as. | `cko-issuing` |

The same values can be set as environment variables instead:
`SUPERHERO_PROFILE`, `SUPERHERO_GITHUB_LOGIN`, `SUPERHERO_SPACELIFT_PROFILE`.
The order is: environment (which is how the plugin passes its settings), then
`settings.json`, then the team profile.

## Requirements

- **Python 3.11+**. The dashboard uses the standard library only; nothing to
  `pip install`.
- **GitHub CLI** (`gh`), signed in (`gh auth status`), with access to the
  `cko-issuing` repos. Merging and re-running checks use your own permissions.
- **Spacelift CLI** (`spacectl`) for the Drifts section. Select a profile once
  with `spacectl profile select <name>`. If you're signed out, the page has a
  button that signs you in.
- **Slack MCP tools** connected in Claude Code, with access to the alert,
  question and recap channels of your team profile. Without them the GitHub and
  Spacelift sections still work. The Slack sections just can't be checked.
- **macOS** for the rich-text copy of the recap (it uses `osascript`). The rest
  works anywhere a browser and Python do.

## Starting a shift

1. Run `superhero start` in a terminal.
2. The dashboard opens in your browser straight away, always at
   http://localhost:8765/. It's served by a small local server that stops by
   itself after about two hours of no use. Running `superhero start` again
   while it's up just opens it. If something else is using port 8765, start
   says so and the log has the details.
3. Within a few seconds the GitHub and Spacelift sections fill in, and Alfred
   gives you the numbers.
4. Alfred asks whether to go through Slack. Click **Yes, please** to check
   alerts, questions and leftovers in one go, or pick just one.
5. With background jobs off, run `/superhero` in Claude Code and leave the
   session open. It joins the running dashboard, waits for the page's buttons
   and does the Slack work when you ask for it. If the dashboard isn't running,
   it tells you to run `superhero start`.

## How the page gets its data

There are two kinds of section, and the difference matters for speed and cost.

**Live sections (GitHub and Spacelift): no Claude involved.** Open PRs, Second
review and Drifts are gathered by the local server using `gh` and `spacectl`.
They load a few seconds after the page opens and again whenever you click
**Refresh** (or press `r`). They cost no Claude tokens, so refresh as often as
you like. The header shows when they were last pulled ("PRs refreshed 09:41").

**Slack sections: Claude, only when you ask.** Alerts, Questions and Leftovers
need judgement: did a human handle this alert? was this question really
answered? These are done by the Claude Code session that started the
dashboard, and only when you click a button. Until then those sections stay out
of sight, and Alfred offers to check them. Each checked section shows when it was
checked ("checked 09:52") and has a **Re-check** button.

If no Claude session is listening (you closed it) and background jobs are off,
the page says so, and the GitHub and Spacelift parts keep working. With
[background Slack jobs](#background-slack-jobs) on, the server does the Slack
work itself.

## Alfred's briefing

At the top of the page, Alfred speaks in a speech bubble:

- **While loading:** "One moment. I'm still going through GitHub and
  Spacelift."
- **Then the overview**, for example: "Good morning. 37 PRs are open: 7 ready
  to merge and 5 failing. 1 PR waits on a second reviewer and 2 drifts want
  confirming." Each number is a link that jumps to its section.
- **Slack:** he asks before reading Slack, then sums up what he found ("3
  alerts nobody picked up, 2 questions waiting, 4 leftovers from last week").
- **The recap:** from Thursday midday to Monday 09:00 he adds "It's nearly the
  end of the week. Shall I draft the recap?" Earlier in the week there's a quiet
  **Draft recap** button in the header instead.

Click **Thanks, Alfred** to fold the briefing to a single line for the rest of
the day. It unfolds by itself when he has something new to say, for example
when a Slack check finishes or the recap is ready, but not just because a count
changed.

## The sections

The side nav lists every section with its count and jumps to it. Sections
that haven't been checked yet are dimmed.

### Alerts

Alerts in the team's alert channels that **no human has replied to or reacted
to**. Bot replies and bot reactions don't count. In particular, Alert Wingman's
automatic 👀 doesn't count as someone handling the alert.

- Rows from the current off-call stretch come first. Older ones (from before
  the last off-call cutoff) sit below a divider. If every row is older, the
  section says so instead.
- Spacelift's own drift notices ("drift detection run was auto-discarded") are
  left out, because the Drifts section already covers drifts. Other Spacelift
  alerts (an outage, a failed deploy) stay.
- Each title links to the Slack message.

### Questions

Questions in the team's question channels that Claude judges **unanswered** or
only **partly answered**. Announcements and chatter are ignored. Claude decides
what counts as a question by reading it, not by looking for a "?". Each row
shows its verdict, when it was asked and the channel, and links to the thread.

**Not ours.** Some questions belong to another team (CMS questions, for
example). Click **Not ours** and the question disappears for the rest of the
week. A re-check won't bring it back, and it stays out of the recap. The ones
you hid are folded at the bottom ("2 marked not ours"), each with **Bring
back**.

### Leftovers from last week

What the previous superhero handed over, lifted from the last recap posted in
the recap channel (within the last 35 days). Every item is checked against the
current state first. A PR that has since merged, a question now answered or
an alert now handled drops off. Anything that can't be checked for sure is
kept, so a real leftover is never lost on a shaky lookup.

**Done.** When you've dealt with a leftover, click **Done**. It leaves the list
and Alfred's numbers, and won't be handed over again in your recap. Done items
are folded at the bottom ("1 marked done"), each with **Bring back**. Notes
without a link can be marked done too.

### Open PRs

Open PRs in the repos the team owns. Ownership comes from the repos' CODEOWNERS
team slugs in the profile. By default it shows the bot PRs the superhero looks
after (Dependabot and Cerebro). PRs by people have a small **human** tag if
the profile includes them.

Each row shows:

- **Checks:** passing, pending or failing. A check that was cancelled or skipped
  and then passed on a later run counts as passing, so a re-run that went green
  doesn't show as a failure. Failing checks link straight to the failed run.
- **Approvals**, as "1/2" against what the repo's branch protection requires.
- **Mergeable:** ready, blocked or conflicts. "Ready" means GitHub would merge
  it now: not a draft, required checks and reviews met, enough approvals for
  the branch it targets.
- **Opened:** how long ago.

A coloured bar down the left edge of a row says at a glance: green is ready to
merge, red has failing checks, amber has conflicts.

Above the table, filter chips (each with its count) narrow by status, type,
team and age (under a week, 1–4 weeks, over a month). A sort menu puts "ready
to merge" first by default.

### Second review

Bot PRs that **you** approved and that still need another approval, and aren't
held up by failing checks or conflicts. Each shows "1 of 2 approvals". A **Copy
reviewer nudge** button copies a ready-to-paste Slack message listing them, so
you can ask the team for the second review.

### Drifts

Spacelift stacks in the team's squads with an **unconfirmed drift**, meaning
drift detection found a change that's waiting for someone to confirm. Each row
shows the plan in Terraform style (**+1 ~2 −0**: add, change, destroy) and
an **Open in Spacelift** button that goes to the drift run itself.

### Metrics

A separate view under the nav. It loads nothing until you press **Load
metrics**. See [Metrics](#metrics).

## What you can do from the page

The page is mostly read-only: it links to Slack, GitHub and Spacelift, where
you do the work. These are the exceptions:

| Button | What happens |
|---|---|
| **Merge** (on a ready PR) | Asks to confirm, then squash-merges with `gh pr merge --squash` as you, pinned to the commit the page showed (a newer push makes it refuse; Refresh and look again). The row disappears once GitHub reports it merged; a merge queue shows **Queued** and the row stays. |
| **Merge all ready** | Merges every ready PR **currently shown**, so your filters apply. It confirms first and reports how many went through. |
| **Re-run** (on a failing check) | Re-runs only the failed jobs of that GitHub Actions run (`gh run rerun --failed`). It only appears for GitHub Actions runs in the org. |
| **Refresh** / `r` | Pulls PRs, second reviews and drifts again. No Claude tokens. |
| **Yes, please**, **Check …**, **Re-check** | Ask the Claude session to read Slack for that section. |
| **Not ours** / **Bring back** (questions) | Hides a question for the week and keeps it out of the recap, or undoes that. |
| **Done** / **Bring back** (leftovers) | Marks a leftover as dealt with, or undoes that. |
| **Sign in to Spacelift** | Runs `spacectl profile login --method browser`. You approve in the browser tab that opens and Drifts reloads by itself. |
| **Copy login command** | Shown when `gh` is signed out. Copies the command to paste in a terminal, then click Refresh. |
| **Copy reviewer nudge** | Copies a Slack message asking for second reviews. |
| **Draft the recap** | Asks the Claude session to draft the recap (see below). |

## What is kept between restarts

Slack checks take Claude a while, so their results are saved and come back
when you restart the dashboard. Coming back after lunch doesn't mean reading
Slack again.

Saved for the **superhero week** (Monday 09:00 to the next Monday 09:00):

- the alerts, questions and leftovers sections, with when they were checked
- questions marked **Not ours**
- leftovers marked **Done**
- the recap, once drafted

They live in `~/.cache/superhero/shift-<team>-<week's Monday>.json`. A new week
starts with a clean page. After the recap, Alfred asks whether to clear the
week's data (**Clear it** / **Keep it**).

GitHub and Spacelift sections aren't saved: they're always pulled fresh.

## The weekly recap and handover

The recap is the end of the shift: what you did, and what the next superhero
inherits. It's written to be read in Slack in under a minute.

**Starting it.** Click **Draft the recap** on the page (Alfred offers it from
Thursday midday), or run `/superhero-recap` in any Claude Code session.

**What goes in.** The week is Monday 09:00 to now.

- **What I did:** only superhero work, never your own feature work.
  - bot PRs you reviewed or merged
  - alerts you replied to or reacted on, each with a short outcome
  - questions you answered
- **Leftovers, handed to the next superhero:**
  - unanswered questions
  - bot PRs still open, as one count
  - drifts still unconfirmed
  - alerts nobody touched, grouped by service or monitor family ("Visa
    Bifrost: 3 untouched: declines, disconnections, echo failures"), each alert
    still linked so the next superhero can re-check it
  - notes carried over from earlier recaps
- **What stays out** (also when `/superhero-recap` runs without the dashboard):
  - questions you marked Not ours
  - leftovers you marked Done
  - Spacelift's drift alerts

It's summarised on purpose: counts instead of long lists, short link labels
instead of full alert titles, and one line of comic flair under the title.

**Never sent for you.** It's created as an **unsent Slack draft** in the recap
channel. In Slack, look under **Drafts & Sent**. On macOS it's also put on your
clipboard as rich text. Slack's message box shows pasted Slack markup (like
`<url|label>`) as plain text, so if the draft looks off, paste the clipboard copy
(⌘V) into the channel instead: links and bold come through properly. To copy it
again: `python3 resume.py copy <recap.txt>` from `skills/superhero`.

**Did everything make it in?** After a recap drafted from the dashboard, Alfred
says how many of the page's open items it hands over, and any item left out is
tagged **not in recap** on the page, so you can see what you'd be dropping.

**The handover.** The posted recap is the handover itself. When the next
superhero starts the dashboard, the Leftovers section reads its leftovers block and
re-checks each item. Every item keeps its link, so nothing is lost in the fun.

## Metrics

Monthly workload numbers, for retros or presentations:

- alerts by source, paging vs warning, out-of-hours share, how many got a human
  reaction, busiest day, noisiest monitors
- questions asked, and by how many people
- bot PRs opened and merged, and median days to merge

From the page, open **Metrics**, pick the number of months and press **Load
metrics**. The server counts bot PRs itself while Claude reads the Slack history,
and the tables fill in as each half arrives. A "coverage gaps" list shows any
missing history. You can also ask Claude for "superhero metrics for the last 6
months" without the dashboard.

Finished months of PR counts are cached for good, so a second load is quick.
GitHub's search API is rate limited, so the first load takes about 40 seconds
per month.

Caveats: a human reaction is a sign someone looked, not proof the alert was
handled; thread counts include bot replies; out-of-hours means weekends plus
weekdays outside 08:00 to the profile's cutoff hour.

## The off-call window

- **Alerts and questions** are read from the most recent Friday 17:00 (London
  time) until now, so Monday's shift always covers the weekend.
- The page splits rows into **this off-call stretch** and **older**. The
  stretch is from the last off-call cutoff (17:00 the previous weekday, or
  Friday 17:00 on a Monday).
- **The recap** covers the whole superhero week, Monday 09:00 to now.

The cutoff hour and timezone come from the team profile.

## Using it for another team

Each team's scope is a profile in `skills/superhero/profiles.py`:

- the GitHub org, and the CODEOWNERS team slugs that mark a repo as yours
- the Slack alert, question and recap channels
- which PR types to show (bots only, or people's PRs too)
- the Spacelift squads and account URL
- the off-call cutoff hour and timezone

To add a team, copy the commented template at the bottom of the file, fill in
every value, and set **Team profile** to its key in the plugin settings. Nothing
else needs editing. An unknown profile fails straight away with the list of
known ones.

## What it will and won't do

- It **reads** Slack only when you click a button, and never reacts, replies or
  posts. The recap is a draft. Background runs have no tool that could send.
- It **writes** to GitHub only when you click Merge, Merge all ready or Re-run,
  always as you, through `gh`, and only after you confirm a merge.
- It never confirms, discards or triggers Spacelift runs. Drifts link out to
  Spacelift.
- The server listens on `localhost` only and rejects requests from other hosts.
  Every action needs a per-run token that only the dashboard page and the local
  Claude session have, so another website can't trigger a merge through your
  browser. The token sits in an owner-only file under `~/.cache/superhero/`.
- The only things stored on disk are the week's Slack results (see above), the
  owned-repo list (24 hours) and finished months of PR metrics, all under
  `~/.cache/superhero/`.

## Troubleshooting

| You see | Do this |
|---|---|
| "Waiting for a Claude session" on a section | Background jobs are off and no Claude Code session is listening. Run `/superhero` in a session and leave it open, or turn background jobs on with `superhero setup`. |
| A section says a background run failed | The reason is on the page. Claude's summary is in the newest folder under `~/.cache/superhero/runs/`; for the full transcript, turn on `keep_sessions` and run it again. "hit its spending cap": raise it in `superhero setup`. |
| `superhero setup`'s Slack test says "no Slack access" | Connect Slack in Claude Code (claude.ai → Settings → Connectors), then run setup again. |
| A GitHub banner with **Copy login command** | `gh` is signed out. Paste the command in a terminal, then click Refresh. |
| A Drifts banner with **Sign in to Spacelift** | Click it and approve in the browser tab. Drifts reloads by itself. |
| GitHub says it's rate limiting | The page backs off and retries. The gather is kept gentle (4 `gh` calls at a time, the repo list cached for a day). |
| A repo changed teams and is missing or still shown | Start once with `SUPERHERO_REFRESH_REPOS=1`, or delete `~/.cache/superhero/repos-<team>.json`. |
| Old Slack results after a busy morning | Click **Re-check** on the section. |
| Can't find the recap draft | In Slack it's under **Drafts & Sent**, addressed to the recap channel. The text is also on your clipboard. |
| The page stopped updating | The server stops after about two hours of no use. Run `superhero start` again. Saved Slack results come back. |

## Development

The code lives in `skills/superhero/`. The recap skill (`skills/superhero-recap/`)
is instructions only and reuses that code.

| File | Role |
|---|---|
| `server.py` | The local server: page, live gathers, job endpoints, merge and re-run, kept data. |
| `render.py` | All HTML, CSS and JavaScript for the page, including Alfred. |
| `jobs.py` | The job board the page and the Claude session share (`wait`, `done`, `fail`, `open-items`). |
| `prs.py`, `second_review.py`, `merge.py` | GitHub: owned repos, PR shaping and checks, second reviews, merge and re-run. |
| `spacelift.py` | Spacelift drifts via `spacectl`, and the sign-in. |
| `slack_triage.py` | Decides whether an alert was handled by a human. |
| `window.py` | The off-call window. |
| `shift.py` | What is kept for the superhero week. |
| `resume.py` | The recap: week, title, leftovers block (write and parse), rich-text copy. |
| `metrics.py` | Monthly metrics. |
| `profiles.py`, `config.py` | Team profiles and the active settings. |
| `settings.py` | `~/.config/superhero/settings.json`: what `superhero setup` saves. |
| `superhero.py` | The `superhero` command: `setup`, `start`, `stop`, `status`, `check`. `bin/superhero` and `install.sh` put it on your PATH. |
| `headless.py` | Background Slack jobs: the prompt, the allowed tools and the `claude -p` run for each job. |

Run the tests from `skills/superhero`:

```bash
python3 -m pytest
```

The logic that can be checked without Slack is unit tested: the window, alert
triage, PR shaping and checks, rendering, the job board, server routes, kept
data and the recap block. Reading Slack and judging questions are done by
Claude, following `SKILL.md`.
