#!/usr/bin/env python3
"""
pull_context.py - Claude Code hook script that pulls fresh context from
the shared brain and prints it to stdout, where Claude Code injects it
into the next turn's context automatically.

Wired into BOTH SessionStart and UserPromptSubmit in
~/.claude/settings.json:

  {
    "hooks": {
      "SessionStart": [
        { "hooks": [{ "type": "command",
                       "command": "python /ABS/PATH/scripts/pull_context.py" }] }
      ],
      "UserPromptSubmit": [
        { "hooks": [{ "type": "command",
                       "command": "python /ABS/PATH/scripts/pull_context.py" }] }
      ],
      "Stop": [
        { "hooks": [{ "type": "command",
                       "command": "python /ABS/PATH/scripts/push_context.py" }] }
      ]
    }
  }

SessionStart fires at chat open, so a brand new session already knows what
the other person did. UserPromptSubmit fires before every subsequent user
message, so a long-running session picks up updates the other person
posted five minutes ago too. Neither injection depends on the model
choosing to look, per the "deterministic hooks, not model judgment" rule
this feature is built around.

Environment (both required for the hook to actually do anything; if
either is missing the script prints nothing and exits 0 so a Claude Code
session running without the brain wired up still starts cleanly):

  BRAIN_URL   base URL of the shared brain (e.g. https://brain.example.com
              or http://127.0.0.1:8000).
  BRAIN_USER  this person's identity (e.g. "Trushi"), used to filter out
              this person's own entries from the pull so nobody re-injects
              their own last turn.

Optional:
  CLAUDE_BRAIN_STATE_DIR  where to keep last-pull timestamp files
                          (default: ~/.claude-brain).

Exit code policy: always 0. A brain that is briefly unreachable is a
sync hiccup, not a session-blocker; the failure gets logged to stderr and
the next pull picks up whatever this one missed. This is a DELIBERATE
difference from notes.py's post_note (which raises loudly on failure to
avoid a decision silently vanishing): a missed turn summary is
recoverable, whereas a session that keeps breaking on brain hiccups is a
worse product than one that quietly runs on slightly stale context.

Uses stdlib only (urllib, json) so a Claude Code session with no venv or
no extra deps still runs the hook.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def _state_dir() -> str:
    d = os.environ.get("CLAUDE_BRAIN_STATE_DIR") or os.path.expanduser("~/.claude-brain")
    os.makedirs(d, exist_ok=True)
    return d


def _last_pull_path(user: str) -> str:
    # keep the identity safe as a filename fragment: only alnum, dash,
    # underscore. Anything else gets flattened to underscore so a name
    # with spaces or slashes does not escape the state dir.
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in user)
    return os.path.join(_state_dir(), f"{safe}_last_pull")


def _read_last_pull(user: str) -> float:
    path = _last_pull_path(user)
    try:
        with open(path) as f:
            return float(f.read().strip())
    except (FileNotFoundError, ValueError):
        # first-run default: one hour ago, so a brand new session doesn't
        # pull the entire brain history on open.
        return time.time() - 3600.0


def _write_last_pull(user: str, ts: float) -> None:
    with open(_last_pull_path(user), "w") as f:
        f.write(str(ts))


def _digest(entries):
    """
    Format a list of context entries as a short plain-text block for
    context injection. Empty list returns empty string so the hook prints
    nothing (which Claude Code treats as "no injection this turn").
    """
    if not entries:
        return ""
    lines = ["## Shared context (updates from your teammate)"]
    for e in entries:
        ts = e.get("ts") or 0.0
        stamp = time.strftime("%H:%M", time.localtime(ts))
        who = e.get("user") or "?"
        kind = e.get("kind") or "turn_summary"
        text = (e.get("text") or "").strip().replace("\n", " ")
        # defensive truncation; the server does not enforce a length limit
        # so a huge entry (from a long transcript) does not swallow the
        # whole context window here.
        if len(text) > 800:
            text = text[:800] + "..."
        lines.append(f"[{stamp}] {who} ({kind}): {text}")
    return "\n".join(lines) + "\n"


def main() -> int:
    url = os.environ.get("BRAIN_URL")
    user = os.environ.get("BRAIN_USER")
    if not url or not user:
        # not configured; do nothing quietly. A Claude Code session
        # without the brain wired up is a legitimate mode.
        return 0

    since = _read_last_pull(user)
    params = urllib.parse.urlencode({"since": since, "exclude_user": user})
    full = f"{url.rstrip('/')}/context?{params}"
    try:
        with urllib.request.urlopen(full, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError,
            ConnectionError) as exc:
        print(f"[pull_context] brain unreachable: {exc}", file=sys.stderr)
        return 0

    entries = body.get("entries", [])
    digest = _digest(entries)
    if digest:
        sys.stdout.write(digest)

    # update the last-pull marker only after a successful read, so a
    # transient failure does not lose the next window of updates.
    _write_last_pull(user, time.time())
    return 0


if __name__ == "__main__":
    sys.exit(main())
