"""Per-team superhero profiles.

Each entry in PROFILES is one team's scope for the superhero dashboard and the
weekly recap: the GitHub org + CODEOWNERS team slugs that mark an owned repo, the
Slack alert/question/recap channels, the Spacelift squads, and the display and
window settings. Teams own their own block here — add yours, then select it with
the SUPERHERO_PROFILE environment variable (see config.py):

    export SUPERHERO_PROFILE=my-team

Two fields are per-person rather than per-team — `github_login` and
`spacelift_profile`. Leave them empty here: each superhero sets them once with
`/plugin configure superhero-plugin@iss-plugins` (or the SUPERHERO_GITHUB_LOGIN /
SUPERHERO_SPACELIFT_PROFILE environment variables), and config.py falls back to
the `gh` login and a profile named after the Spacelift account.

Required keys per profile: display_name, org, github_login, team_slugs,
alert_channels, question_channels, recap_channel, slack_archive_base,
spacelift_squads, spacelift_account_url, spacelift_profile, cutoff_hour, tz.
`pr_types` is optional (omit, [], or None to show every open PR).
"""

# The profile used when SUPERHERO_PROFILE is unset.
DEFAULT_PROFILE = "issuing-payments"

PROFILES = {
    "issuing-payments": {
        # Shown in the dashboard header and the "owned repos" section hint.
        "display_name": "Issuing-payments",

        # GitHub org that owns the repositories.
        "org": "cko-issuing",
        # Per-user: GitHub login of the person on shift — the recap uses it to
        # reconstruct "what I did" (PRs they merged/approved).
        "github_login": "",
        # CODEOWNERS team slugs (written as @<org>/<slug>) that mark a repo as
        # owned by this team. Confirm against the repos' actual CODEOWNERS.
        "team_slugs": ["core-payments", "payments-experience", "processing", "scheme", "sdet"],

        # Slack channels that carry alerts (raw title dump).
        "alert_channels": ["issuing-payment-patterns", "issuing-payments-alerts"],
        # Slack channels that carry questions (Claude-judged).
        "question_channels": ["ask-issuing", "issuing-vip-lounge", "issuing-payments"],
        # Channel where the weekly recap is drafted and later read back as the
        # handoff (next week's dashboard lifts its leftovers from here).
        "recap_channel": "issuing-payments",
        # Base URL for Slack permalinks (<base>/archives/<channel_id>/p<ts>).
        "slack_archive_base": "https://checkout.enterprise.slack.com",

        # PR types shown. Defaults to the bot/agent PRs the superhero shepherds;
        # add "human" (or set to [] / None / omit) to show every open PR.
        "pr_types": ["dependabot", "cerebro"],

        # Spacelift (Terraform): squads whose stacks count as this team's, and
        # the account URL for building stack/run links.
        "spacelift_squads": ["payments", "processing", "scheme"],
        "spacelift_account_url": "https://cko-issuing.app.spacelift.io",
        # Per-user: the spacectl profile name (used in the auth-banner text; the
        # server itself uses whichever profile `spacectl profile select` made
        # active).
        "spacelift_profile": "",

        # Off-call window: evening cutoff hour, interpreted in `tz`.
        "cutoff_hour": 17,
        "tz": "Europe/London",
    },

    # --- Add your team below. Copy the block above and edit every value. ---
    # "my-team": {
    #     "display_name": "My-team",
    #     "org": "my-org",
    #     "github_login": "my-github-login",
    #     "team_slugs": ["my-codeowners-slug"],
    #     "alert_channels": ["my-alerts"],
    #     "question_channels": ["ask-my-team"],
    #     "recap_channel": "my-team",
    #     "slack_archive_base": "https://myco.enterprise.slack.com",
    #     "pr_types": ["dependabot", "cerebro"],
    #     "spacelift_squads": ["my-squad"],
    #     "spacelift_account_url": "https://my-org.app.spacelift.io",
    #     "spacelift_profile": "me",
    #     "cutoff_hour": 17,
    #     "tz": "Europe/London",
    # },
}
