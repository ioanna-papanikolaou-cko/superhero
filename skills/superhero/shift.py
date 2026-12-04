"""What the dashboard keeps for one superhero week, on disk.

Claude's results (alerts, questions, leftovers) and the drafted recap survive a
dashboard restart, so coming back after lunch does not mean asking Slack again.
One file per profile and superhero week (Monday 09:00 to Monday 09:00, the same
week the recap covers). It stays until the superhero clears it, which the page
offers once the recap is drafted.
"""

import glob
import json
import os
import tempfile
import threading
from datetime import datetime

import config
from resume import recap_period
from window import local_now

# The server is threaded: a Slack result and a Not ours / Done click can land
# together. Every read-modify-write (and clear) holds this lock.
_LOCK = threading.RLock()

KEPT = ("alerts", "questions", "leftovers", "recap", "excluded_questions", "done_leftovers")


def _dir() -> str:
    return os.environ.get("SUPERHERO_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "superhero")


# A running dashboard is bound to the week it started in (see pin): left open
# across Monday 09:00 it keeps writing to its own week, never mixing last
# week's marks into the new one. Restarting it starts the new week.
_PINNED: datetime | None = None


def pin(now: datetime | None = None) -> str:
    """Bind this process to the week containing `now` (default: now)."""
    global _PINNED
    _PINNED = recap_period(now or local_now())[0]
    return week_key()


def week_key(now: datetime | None = None) -> str:
    return recap_period(now or _PINNED or local_now())[0].strftime("%Y-%m-%d")


def path(now: datetime | None = None) -> str:
    return os.path.join(_dir(), f"shift-{config.PROFILE_NAME}-{week_key(now)}.json")


def load(now: datetime | None = None) -> dict:
    """This week's kept data, {} when there is none (or it is unreadable)."""
    try:
        with open(path(now)) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(key: str, value, now: datetime | None = None) -> None:
    """Keep one part (a section, or the recap) for this week. Best effort: a full
    disk or a read-only home must never break the dashboard."""
    if key not in KEPT:
        return
    with _LOCK:
        data = load(now)
        data[key] = value
        _write(path(now), data)


def _write(dest: str, data: dict) -> None:
    try:
        os.makedirs(_dir(), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=_dir(), prefix=".shift-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(data, fh)
            os.replace(tmp, dest)
        except Exception:
            os.unlink(tmp)  # never leave a half-written temp file behind
            raise
    except OSError:
        pass  # best effort: the page keeps working, the week just isn't saved


def done_refs(rows: list[dict]) -> list[str]:
    """What the recap must not hand over again: every member link of each Done
    leftover, or a note's text."""
    out = []
    for r in rows:
        links = [lk.get("url") for lk in r.get("links") or [] if lk.get("url")]
        out.extend(links or [r.get("url") or r.get("text")])
    return out


def marks(now: datetime | None = None) -> dict:
    """This week's Not ours and Done marks, for a recap drafted outside the
    dashboard: {"not_ours": [urls], "done": [url, or text for notes]}."""
    kept = load(now)
    return {"not_ours": [r.get("permalink") for r in kept.get("excluded_questions") or []],
            "done": done_refs(kept.get("done_leftovers") or [])}


def clear(now: datetime | None = None) -> int:
    """Forget this superhero week's kept data (other weeks stay). Returns how
    many files went."""
    with _LOCK:
        return _clear([path(now)])


def clear_all() -> int:
    """Forget every kept week for this profile."""
    with _LOCK:
        return _clear(glob.glob(os.path.join(_dir(), f"shift-{config.PROFILE_NAME}-*.json")))


def _clear(paths: list[str]) -> int:
    gone = 0
    for p in paths:
        try:
            os.remove(p)
            gone += 1
        except OSError:
            pass  # removed by someone else meanwhile: nothing left to clear
    return gone


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["marks"]:
        json.dump(marks(), sys.stdout)
        print()
    else:
        sys.exit("usage: shift.py marks")
