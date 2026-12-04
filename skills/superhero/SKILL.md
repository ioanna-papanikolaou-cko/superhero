---
name: superhero
description: Use when starting or running a superhero / off-call shift - "run superhero", "superhero dashboard", "start my superhero shift", "what's on my superhero plate". Produces a read-only browser dashboard of unhandled off-call alerts, open team PRs, and unanswered Slack questions for the last off-call window. Team scope is configurable per team via profiles.
---

# Superhero shift dashboard

Open the shift dashboard **immediately**, then do Claude work only when the
superhero asks for it from the page. The page is read-only (no approve / reply /
react / ticket); every item links out to Slack or GitHub where the human does
the work. The **one** action it can take is merging a PR: each PR that is ready
to merge gets a **Merge** button that confirms, then squash-merges it via
`gh pr merge --squash`.

How the page is fed:

- **Live sections — no Claude tokens.** Open PRs, Awaiting a second reviewer and
  Drifts are gathered by the server (`gh` + `spacectl`) right after the page
  opens and again on its **Refresh** button. You never gather these.
- **Claude sections — on demand.** Unhandled alerts, Questions and Leftovers
  each start as one line with a **Check …** button. Clicking it queues a *job*;
  you do that job (and only that job) and post the result, and the page fills
  the section in. **Do not read Slack before a button asks for it.**
- **Metrics — on demand.** The page's Metrics view has a **Load metrics**
  button. The server counts bot PRs itself; the Slack half arrives as a
  `metrics` job.

**Run everything from the skill directory** so the Python modules import, with
the superhero's plugin settings exported (an unset setting still shows as a
`${user_config...}` placeholder or is empty: leave that variable out, and
config.py falls back to the default profile, the `gh` login and the account's
Spacelift profile):

```bash
cd "${CLAUDE_PLUGIN_ROOT}/skills/superhero"
export SUPERHERO_PROFILE="${user_config.team_profile}"
export SUPERHERO_GITHUB_LOGIN="${user_config.github_login}"
export SUPERHERO_SPACELIFT_PROFILE="${user_config.spacelift_profile}"
```

Settings are changed with `/plugin configure superhero-plugin@iss-plugins`.

Scope is **per team**. Each team's org, CODEOWNERS slugs, Slack channels,
Spacelift squads, display name, and window live in a named profile in
`profiles.py`; `config.py` exposes the active one.

## 0. Pick your team profile

The active profile defaults to `profiles.DEFAULT_PROFILE`. To run as a different
team, set `SUPERHERO_PROFILE` (and keep it set for every command below — export
it in this shell):

```bash
export SUPERHERO_PROFILE=<your-team>     # omit to use the default team
```

If your team isn't listed, add a profile block to `profiles.py` (copy the
commented template) — no other file needs editing. Per-person fields
(`github_login`, `spacelift_profile`) can be overridden with
`SUPERHERO_GITHUB_LOGIN` / `SUPERHERO_SPACELIFT_PROFILE` instead of editing the
profile.

## 1. Start the dashboard (first, before anything else)

```bash
python3 server.py          # run in the background; prints http://localhost:<port>/
```

(The superhero may already have started it from a terminal with `superhero
start`; that's the same server.) Run it **in the background** — it serves until ~2h idle. It prints the URL and
opens the browser at once; PRs and drifts load into the page a few seconds
later. If a dashboard for this profile is already running it prints that URL
with `(already running)` and exits, which is fine.

Tell the user the URL. The butler at the top of the page sums up GitHub and
Spacelift as they load and asks before any Slack work ("Yes, please" queues the
alerts, questions and leftovers jobs together). Then go straight to step 2. Spacelift uses the **currently-selected**
`spacectl` profile, so the superhero must have run
`spacectl profile select <their profile>` once. A **Spacelift auth lapse shows a
"Sign in to Spacelift" button** in the Drifts banner: the server runs
`spacectl profile login --method browser` (no terminal input), the superhero
approves in the browser tab, and Drifts reloads by itself — you do nothing. A
**gh auth lapse** shows a "Copy login command" button instead (gh's login needs
a terminal); the superhero pastes it and hits **Refresh**.

## 2. Wait for a button, do the job, post it, wait again

```bash
python3 jobs.py wait       # run in the background
```

Run it **in the background**. It exits when the superhero clicks a button and
prints one job per line: `alerts`, `questions`, `leftovers`, `recap`, or
`metrics --months N`. For each line:

1. Do that job, following its section below.
2. Post the result (or the failure):

   ```bash
   python3 jobs.py done <job> <result.json>
   python3 jobs.py fail <job> "<short reason>"     # e.g. a channel you can't read
   ```

3. Start `python3 jobs.py wait` in the background again.

If the superhero turned on background Slack jobs (`superhero setup`), the server
also runs jobs itself with `claude -p`; whichever of you takes a job first does
it, so a `wait` may simply return nothing for a while.

Keep this loop going for the whole shift. Stop when `wait` prints
`server stopped` (the dashboard idled out; re-run `/superhero` to restart it).
While you are working on one job the page shows any other clicked job as
queued; the next `wait` returns it immediately.

A job posted without a click is accepted too, so if the user asks for
**everything up front** ("full run", "check it all"), do the alerts, questions
and leftovers jobs straight away and post each as it finishes.

Result files, one per job (write them in the scratchpad):

| Job | `done` file |
|---|---|
| `alerts` | the JSON array `slack_triage.py` prints |
| `questions` | the JSON array of question rows |
| `leftovers` | the JSON array of surviving items, or `{"rows": [], "note": "no recap in the last 35 days"}` |
| `metrics` | the report written by `metrics.py slack --out <file>` |
| `recap` | `{"channel": "<recap channel>", "items": [every url in the drafted leftovers list]}` |

Results for alerts, questions, leftovers and the recap, plus questions marked
**Not ours** and leftovers marked **Done**, are kept on disk for the
superhero week (`shift.py`, under `~/.cache/superhero/`), so a restarted
dashboard shows them again without new Slack work. They stay until the superhero
clicks **Clear it** after the recap.

## The window (alerts and questions jobs)

Compute it when a job needs it, not before:

```bash
python3 window.py          # prints: <weekend-start-iso> <fresh-cutoff-iso> <end-iso>
python3 -c "import config; print('alerts:', config.ALERT_CHANNELS); \
  print('questions:', config.QUESTION_CHANNELS); print('recap:', config.RECAP_CHANNEL)"
```

- **`weekend-start`** — Friday clock-off (17:00) of the most recent weekend. Use
  `[weekend-start, end)` as the window for gathering alerts and questions, so
  the shift always reaches back to the weekend, not just to the previous
  off-call.
- **`fresh-cutoff`** — the previous off-call cutoff. The page already knows it
  and splits rows into fresh vs. older; you don't classify rows yourself.
- **`end`** — now.

**Use the channel names printed above** wherever the jobs below show example
channels.

## Job: `alerts` (raw title dump)

For each channel in `config.ALERT_CHANNELS` (printed above — the default
profile's are `issuing-payment-patterns`, `issuing-payments-alerts`):

- Resolve each channel name to its id with `slack_search_channels`.
- Read the channel's messages for `[weekend-start, end)` **once** with
  `slack_read_channel` in **`response_format: detailed`** — it carries each
  message's `Message TS`, reaction summary (emoji + counts), and thread reply
  count in a single call, so you never need to re-read. Page only if the window
  exceeds the message limit. A large alert channel overflows the inline token cap
  and is saved to a file; parse that file instead of re-fetching.
- A message is **handled** only if a *human* replied or reacted; bot replies and
  bot-only reactions never count. Classify humans vs bots by Slack identity: bots
  have `*@slack-bots.com` sender emails / `bot_id` / `subtype: bot_message` /
  `is_bot`; humans have real workspace emails. Note *Alert Wingman* auto-reacts
  `:eyes:` on nearly every alert — a bot, so it does **not** count as handling.
- **Don't re-confirm what you've already established, and don't look up what
  can't change the verdict.** The detailed read already gives you, per message,
  its reaction emojis+counts and reply count. Then:
    - **Sample the auto-reactor once per channel:** `slack_get_reactions` on 2–3
      lone-`:eyes:` messages to confirm Alert Wingman owns them. After that, treat
      every other no-reply message whose only reaction is **a single** `:eyes:`
      (count 1) as **bot-only → unhandled** with no further call. (A rare
      human-only-`:eyes:` would just surface one extra alert — the safe direction.)
      An `:eyes:` with a **count above 1** means someone besides the bot may have
      reacted: check who with `slack_get_reactions` before calling it unhandled.
    - **Only investigate** a message that has a **non-`:eyes:` reaction** or a
      **thread reply.** Thread-first: `slack_read_thread` — any human reply =
      handled, stop. Call `slack_get_reactions` only when the thread is bot-only
      and a reaction is the sole remaining signal. Custom team emojis (`agoda`,
      `point_up`, `ack`, `dontpanic`, `deployment`, `seb-lurk`, …) are almost
      always humans; one confirming call suffices, not one per message.
    - **Batch** all independent lookups into a single message.
- Build one JSON array of message objects in this shape (include `channel_id` —
  `slack_triage.py` builds a working permalink from it and `ts`) and write it to
  a temp file, then classify:

```json
[{"ts":"1793530867.219259","text":"...","channel":"issuing-payments-alerts","channel_id":"C06Q9MKLGAG",
  "replies":[{"is_bot":false}], "reactions":[{"users_are_bot":[true,false]}]}]
```

```bash
python3 slack_triage.py /tmp/superhero_alerts_raw.json   # prints unhandled rows JSON
```

Save that output to a file and post it: `python3 jobs.py done alerts <file>`.

If a channel can't be read, don't post a partial list as if it were complete —
`python3 jobs.py fail alerts "issuing-payment-patterns not accessible"`.

## Job: `questions` (model judgment)

For each channel in `config.QUESTION_CHANNELS` (printed above — the default
profile's are `ask-issuing`, `issuing-tech`, `issuing-payments`):

- Read the channel's messages for `[weekend-start, end)` **once in
  `response_format: detailed`** — it gives each message's `Message TS` (needed for
  the permalink and for thread reads) and its thread reply count, so you never
  re-read just to recover `ts`. If the window holds more than one page, follow
  every `cursor` until there are no more messages (never re-read a page you have),
  so a question on a later page isn't missed. Then read threads **only** for the top-level
  messages you judge to be genuine questions (below), and skip the thread read
  where the detailed metadata already settles the verdict (e.g. a genuine question
  with zero replies is `unanswered`).
- **Decide which top-level messages are genuine questions** — someone asking the
  team for help or an answer (not announcements, FYIs, or chatter). This is your
  judgment, not a `?`/keyword rule.
- For each question, read the thread and assign a verdict: `answered`,
  `partial`, or `unanswered` — did the replies actually resolve it?
- Keep only `unanswered` and `partial`. Do **not** draft answers.

Produce question rows in this shape (include the message `ts` for the date, and
build `permalink` as `<SLACK_ARCHIVE_BASE>/archives/<channel_id>/p<ts without the
dot>` — same rule `slack_triage.make_permalink` uses):

```json
[{"verdict":"unanswered","channel":"ask-issuing","text":"<question>","ts":"1793510503.573139",
  "permalink":"https://checkout.enterprise.slack.com/archives/C024Q8YKM89/p1793510503573139"}]
```

Post the array with `python3 jobs.py done questions <file>`. If a channel can't be
read, `python3 jobs.py fail questions "<channel> not accessible"`.

## Job: `leftovers` (handoff)

Surface what the previous superhero handed over:

- Find the most recent recap in `config.RECAP_CHANNEL` (default profile:
  `issuing-payments`) whose title starts with `🦸 Superhero recap — week of`
  (`slack_search_public_and_private`, keyword "Superhero recap", `in:#<recap
  channel>`: the recap channel can be private, e.g. `#issuing-payments`, and the
  public-only search never sees it), by anyone, within ~35 days. If none, post `{"rows": [], "note": "no recap in the last 35 days"}`.
- Parse its leftovers block: `python3 resume.py parse <recap.txt>` → a list of
  `{kind,text,url}` items.
- **Re-validate each against current state** and drop the resolved ones: a `pr`
  whose `gh pr view <url> --json state` is no longer OPEN; a `question` now
  answered; an `alert` now handled; a `drift` only once Spacelift itself says
  it's settled: `spacectl stack show --id <stack> --output json` no longer has
  the stack UNCONFIRMED. Absence from the Drifts section is not proof (it may
  still be loading, or the stack's runs couldn't be read); if the lookup fails
  or is unclear, keep the item. A grouped
  item (one with `links`, e.g. "Visa Bifrost: 3 untouched") is re-checked member
  by member: drop the members that are handled, keep the item while any is left,
  and update its count and `links`. Keep every `note` item as-is (no
  machine-checkable resolution). If a re-check can't be resolved (lookup errors,
  link unreachable), **keep** the item — never silently drop a real leftover on
  an ambiguous check.
- Post the survivors: `python3 jobs.py done leftovers <file>`.

## Job: `recap` (end of the week, on request)

The butler offers "shall I draft the recap?" on the page. When this job arrives:

1. Get what the page shows as still open: `python3 jobs.py open-items` prints
   `{"items": [{"kind", "text", "url"}, ...], "not_ours": [urls]}` (alerts nobody
   touched, questions not fully answered, last week's leftovers, open bot PRs,
   unconfirmed drifts from the Drifts section). Spacelift's drift alerts are left
   out on purpose (the Drifts section covers them): never add them as alerts.
   `not_ours` are questions the superhero marked as another
   team's (e.g. CMS): **never put those in the recap**, even if you find them again.
   `done` are leftovers the superhero marked Done (url, or text for notes): they
   are dealt with, so **never hand them over again**; you may count them under
   "What I did".
2. Follow the `superhero-recap` skill to draft the recap, with one change to its
   leftovers step: **start from these open items**. Drop one only if it is
   resolved by now (answered, merged, confirmed), then add what the skill finds
   over the rest of the week. Keep each item's `url` exactly as given.
3. Create the unsent Slack draft as that skill says (never send it).
4. Post `{"channel": "<recap channel>", "link": "<channel_link from the draft
   result>", "items": [<url of every open item the draft hands over>]}`. An item
   folded into a grouped leftover (e.g. one of "Visa Bifrost: 3 untouched")
   counts as handed over: include its url too. The page then marks each open item **in recap** or **not in
   recap** and says how many made it in.

## Job: `metrics --months N` (on request — never part of a shift run)

Arrives when the superhero clicks **Load metrics** in the page's Metrics view.
The server is already counting the bot PRs (`gh`, shown as progress on the
page), so for the job do **only the Slack half — steps 2 and 3 below** with the
job's `N` — then post the report:

```bash
python3 metrics.py slack --months N --out <scratchpad>/metrics_slack.json <dump-dir>
python3 jobs.py done metrics <scratchpad>/metrics_slack.json
```

When asked for metrics in conversation instead ("metrics for the last 6
months", "numbers for a presentation"), without the dashboard, use `metrics.py`
end to end as below. It reports, per calendar month:
alert volume by source, paging-level vs warning, out-of-hours share, share with a
human reaction, busiest day, top monitors; question posts and askers; and bot PRs
(Dependabot / Cerebro) opened, merged, and median days to merge.

1. **Bot PRs — fully scripted** (`gh`, zero Claude tokens, ~40 s per month because
   the GitHub search API is rate limited). Run it in the background first:

   ```bash
   python3 metrics.py prs --months 6 --out <scratchpad>/metrics_prs.json
   ```

2. **Slack pages — Claude fetches, the script counts.** Make an empty dump
   directory in the scratchpad. For each channel in `config.ALERT_CHANNELS` and
   the main question channel, call `slack_read_channel` with `oldest`/`latest` set
   to the month boundaries, `response_format: detailed`, `limit: 100`, one call
   per month, all months in one message. Then follow every `cursor` until
   "no more messages".
   - Results over the inline cap are saved to a file by the harness — copy (`cp`)
     those files into the dump directory; never read them into context.
   - A page that comes back **inline** (usually the last, short page of a chain)
     is not on disk: save its JSON verbatim into the dump directory with Write.
   - Do not tally anything by hand, and do not read threads or reactions — the
     detailed page already carries reply counts and reaction names.

3. **Aggregate and check coverage:**

   ```bash
   python3 metrics.py slack --months 6 --format md <dump-dir>
   ```

   The "Coverage gaps to check" section lists pages whose continuation cursor was
   never fetched and alert-channel days with no messages. Fetch the listed
   cursors and rerun until only genuinely quiet days remain. Report any gap you
   leave open.

4. `python3 metrics.py all --months 6 --format md --out <file> <dump-dir>` gives
   the combined report. Use `--from YYYY-MM --to YYYY-MM` for an explicit range.

Caveats to pass on with the numbers: "human reaction" (any emoji other than the
Alert Wingman's `:eyes:`) is a proxy for someone having looked, not a handling
rate; thread counts include bot replies; out-of-hours is weekends plus weekdays
outside 08:00–`cutoff_hour` in the profile's timezone.
