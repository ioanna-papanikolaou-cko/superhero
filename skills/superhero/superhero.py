"""superhero: set up and run the superhero shift dashboard from a terminal.

    superhero setup     check the tools, pick your team, save your settings,
                        optionally turn on background Slack jobs, install the command
    superhero start     start the dashboard in the background and open it
    superhero stop      stop it (closing the browser tab does not)
    superhero status    is it running, where, and what the background runs cost
    superhero check     only the tool checks from setup, changing nothing
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)

import profiles  # noqa: E402
import settings  # noqa: E402

BIN_DIR = os.path.join(os.path.expanduser("~"), ".local", "bin")
# Connector tools are deferred: the model has to load them with ToolSearch before
# calling them, and a weaker model gives up early unless told to look first.
SLACK_TEST = ('Load the tool {tool} with ToolSearch (query "select:{tool}"), then call it with '
              'query "{channel}". Reply with only the first matching channel name. Reply '
              'NO_SLACK_TOOL only if ToolSearch cannot find that tool.')


# ---------- small helpers ----------

def _say(msg: str = "") -> None:
    print(msg, flush=True)


def _ok(msg: str, _fix: str = "") -> None:
    _say(f"  ✓ {msg}")


def _bad(msg: str, fix: str = "") -> None:
    _say(f"  ✗ {msg}" + (f"\n      → {fix}" if fix else ""))


def _run(args: list[str], timeout: float = 20) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def ask(prompt: str, default: str = "", input_fn=input) -> str:
    shown = f" [{default}]" if default else ""
    try:
        got = input_fn(f"{prompt}{shown}: ").strip()
    except EOFError:
        got = ""
    return got or default


def ask_yes(prompt: str, default: bool = False, input_fn=input) -> bool:
    got = ask(f"{prompt} ({'Y/n' if default else 'y/N'})", "", input_fn).lower()
    return default if not got else got.startswith("y")


# ---------- checks ----------

def check_tools() -> dict:
    """What setup needs, each as True/False, printing a fix for anything missing."""
    _say("Checking your tools:")
    got = {}
    got["python"] = sys.version_info >= (3, 11)
    (_ok if got["python"] else _bad)(f"Python {sys.version.split()[0]}"
                                     + ("" if got["python"] else " (3.11 or newer needed)"))

    gh = shutil.which("gh")
    auth = _run(["gh", "auth", "status"]) if gh else None
    got["gh"] = bool(auth and auth.returncode == 0)
    if got["gh"]:
        _ok("GitHub CLI signed in")
    elif gh:
        _bad("GitHub CLI isn't signed in", "gh auth login")
    else:
        _bad("GitHub CLI (gh) not found", "brew install gh && gh auth login")

    sl = shutil.which("spacectl")
    cur = _run(["spacectl", "profile", "current"]) if sl else None
    got["spacectl"] = bool(cur and cur.returncode == 0 and cur.stdout.strip())
    if got["spacectl"]:
        _ok(f"spacectl profile {cur.stdout.strip()!r} selected")
    elif sl:
        _bad("no spacectl profile selected (the Drifts section needs one)",
             "spacectl profile login <name>  (then: spacectl profile select <name>)")
    else:
        _bad("spacectl not found (the Drifts section needs it)", "brew install spacelift-io/spacelift/spacectl")

    got["claude"] = bool(shutil.which("claude"))
    (_ok if got["claude"] else _bad)(
        "Claude Code CLI found" if got["claude"] else "Claude Code CLI (claude) not found",
        "" if got["claude"] else "https://docs.claude.com/en/docs/claude-code/setup")
    return got


def slack_test(prefix: str, channel: str, model: str) -> tuple[bool, str]:
    """One tiny unattended Slack read through `claude -p`: proves background
    jobs can reach the Slack connector. Returns (ok, what happened)."""
    tool = prefix + "slack_search_channels"
    out = _run(["claude", "-p", SLACK_TEST.format(tool=tool, channel=channel), "--no-session-persistence",
                "--output-format", "json",
                "--model", model, "--max-budget-usd", "1", "--permission-mode", "dontAsk",
                "--allowedTools", tool,
                "--disallowedTools", "Bash", "Read", "Edit", "Write", "WebFetch", "WebSearch", "Task"],
               timeout=180)
    if not out or out.returncode != 0:
        return False, (out.stderr.strip()[-300:] if out else "claude didn't run")
    try:
        meta = json.loads(out.stdout)
    except ValueError:
        return False, "claude's reply wasn't JSON"
    result = str(meta.get("result") or "").strip()
    cost = meta.get("total_cost_usd")
    cost_s = f" (cost ${cost:.2f})" if isinstance(cost, (int, float)) else ""
    if not result or "NO_SLACK_TOOL" in result or meta.get("permission_denials"):
        return False, f"no Slack access: {result or 'empty reply'}{cost_s}"
    return True, f"found {result}{cost_s}"


# ---------- setup ----------

def _gh_login() -> str:
    out = _run(["gh", "api", "user", "--jq", ".login"], timeout=10)
    return out.stdout.strip() if out and out.returncode == 0 else ""


def install_command(bin_dir: str = BIN_DIR) -> str:
    """Link `superhero` into ~/.local/bin. Returns the link's path."""
    os.makedirs(bin_dir, exist_ok=True)
    link, target = os.path.join(bin_dir, "superhero"), os.path.join(REPO, "bin", "superhero")
    if os.path.islink(link) or os.path.exists(link):
        os.remove(link)
    os.symlink(target, link)
    return link


def cmd_setup(input_fn=input) -> int:
    _say("Superhero setup\n===============\n")
    tools = check_tools()
    if not tools["python"]:
        return 1
    current = settings.load()
    _say("\nYour team:")
    for name, p in sorted(profiles.PROFILES.items()):
        _say(f"  - {name}  ({p.get('display_name', name)})")
    while True:
        team = ask("Team profile", current["team_profile"] or profiles.DEFAULT_PROFILE, input_fn)
        if team in profiles.PROFILES:
            break
        _say(f"  {team!r} isn't a profile. Add your team to skills/superhero/profiles.py, or pick one above.")
    prof = profiles.PROFILES[team]
    login = ask("Your GitHub login", current["github_login"] or _gh_login(), input_fn)
    host = (prof.get("spacelift_account_url") or "").split("//")[-1].split(".")[0] or "spacelift"
    spacelift_profile = ask("Your spacectl profile name", current["spacelift_profile"] or host, input_fn)

    bg = dict(current["background"])
    _say("""
Background Slack jobs
---------------------
With these on, the dashboard reads Slack by itself (unhandled alerts, questions,
last week's leftovers, the recap draft, Slack metrics) by running `claude -p`
when you click a button. No Claude Code session needs to be open.

  - Each click is one unattended Claude run, using your own Claude login and Slack
    connector. It can only use the Slack read tools (plus the unsent recap draft)
    and the few scripts that job needs. It never sends a Slack message.
  - It costs money: roughly $0.50-$3 a job, depending on how busy Slack was. The page
    shows what each run cost, and every run stops at your spending cap.
  - Off: the Slack sections wait for /superhero in Claude Code, as before.""")
    bg["enabled"] = ask_yes("Turn background Slack jobs on?", bool(bg["enabled"]), input_fn)
    if bg["enabled"]:
        if not tools["claude"]:
            _bad("background jobs need the claude CLI: turning them off for now")
            bg["enabled"] = False
        else:
            bg["model"] = ask("Model for background jobs (sonnet is cheaper, opus is more careful)",
                              bg["model"], input_fn)
            while True:
                try:
                    bg["max_budget_usd"] = float(ask("Spending cap per run, in USD",
                                                     str(bg["max_budget_usd"]), input_fn))
                    break
                except ValueError:
                    _say("  a number, please (e.g. 2)")
            if ask_yes("Test Slack access now? (one tiny Slack read, about $0.40)", True, input_fn):
                ok, what = slack_test(bg["slack_tool_prefix"], prof["recap_channel"], bg["model"])
                (_ok if ok else _bad)(what, "" if ok else
                                      "connect Slack in Claude Code (claude.ai → Settings → Connectors), "
                                      "then run superhero setup again")
                if not ok and not ask_yes("Keep background jobs on anyway?", False, input_fn):
                    bg["enabled"] = False

    path = settings.save({"team_profile": team, "github_login": login,
                          "spacelift_profile": spacelift_profile, "background": bg})
    _say(f"\nSaved your settings to {path}")

    linked = shutil.which("superhero") or os.path.lexists(os.path.join(BIN_DIR, "superhero"))
    if not linked and ask_yes(f"Install the `superhero` command in {BIN_DIR}?", True, input_fn):
        _ok(f"linked {install_command()}")
        linked = True
    if linked and not shutil.which("superhero"):
        _say(f'  add it to your PATH: echo \'export PATH="$PATH:{BIN_DIR}"\' >> ~/.zshrc  (then open a new terminal)')
    _say("""
Done. Everyday use:
  superhero start     open the dashboard (it runs in the background)
  superhero stop      close it (closing the browser tab doesn't)
  superhero status    is it running, and what the background runs cost
Run `superhero setup` again any time to change these.""")
    return 0


# ---------- start / stop / status ----------

def _log_file() -> str:
    import jobs
    return os.path.join(jobs._private_dir(), "server.log")


def cmd_start(open_browser: bool = True, wait_s: float = 15) -> int:
    import jobs
    if jobs.alive():
        url = jobs.server_url() + "/"
        _say(f"{url} (already running)")
        if open_browser:
            webbrowser.open(url)
        return 0
    log = open(_log_file(), "a")
    env = dict(os.environ)
    if not open_browser:
        env["SUPERHERO_NO_BROWSER"] = "1"
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "server.py"), "--serve"], cwd=HERE, env=env,
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if jobs.alive():
            bg = settings.load()["background"]
            _say(f"{jobs.server_url()}/")
            _say("Background Slack jobs: " + (f"on ({bg['model']}, cap ${bg['max_budget_usd']} a run)"
                                              if bg["enabled"] else "off (run /superhero in Claude Code for Slack)"))
            _say("Stop it with: superhero stop")
            return 0
        if proc.poll() is not None:  # it quit (e.g. the port is taken): no point waiting
            break
        time.sleep(0.3)
    _say(f"The dashboard didn't come up on port {jobs.PORT}. See {_log_file()}")
    return 1


def cmd_stop(wait_s: float = 10) -> int:
    import jobs
    if not jobs.alive():
        _say("not running")
        return 0
    try:
        jobs._call("/shutdown", {}, timeout=5)
    except Exception:  # noqa: BLE001 - fall back to the pid below
        pass
    deadline = time.time() + wait_s
    while time.time() < deadline and jobs.alive():
        time.sleep(0.3)
    if jobs.alive():
        try:
            with open(jobs.port_file()) as fh:
                os.kill(int(json.load(fh)["pid"]), signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            _say("couldn't stop it")
            return 1
    _say("stopped")
    return 0


def cmd_status() -> int:
    import config
    import headless
    import jobs
    bg = settings.load()["background"]
    running = jobs.alive()
    _say(f"Dashboard:  {jobs.server_url() + '/' if running else 'not running'}")
    _say(f"Team:       {config.PROFILE_NAME}  (GitHub {config.GITHUB_LOGIN or '?'})")
    _say("Background: " + (f"on ({bg['model']}, cap ${bg['max_budget_usd']} a run)" if bg["enabled"] else "off"))
    costs = headless.load_costs()
    if costs:
        _say("Last background runs:")
        for job, c in sorted(costs.items()):
            _say(f"  {job:<10} ${c.get('usd', 0):.2f}  {c.get('at', '')}")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "setup":
        return cmd_setup()
    if cmd == "start":
        return cmd_start(open_browser="--no-browser" not in argv)
    if cmd == "stop":
        return cmd_stop()
    if cmd == "status":
        return cmd_status()
    if cmd == "check":
        return 0 if all(check_tools().values()) else 1
    _say(__doc__.strip())
    return 0 if cmd in ("-h", "--help", "help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
