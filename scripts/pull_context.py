#!/usr/bin/env python3
"""
pull_context.py - Claude Code hook script that pulls fresh turn summaries
from the Supabase turn_summaries table and prints them to stdout, where
Claude Code injects them into the next turn's context automatically.

Wired into BOTH SessionStart and UserPromptSubmit in .claude/settings.json:

  {
    "hooks": {
      "SessionStart": [
        { "hooks": [
            { "type": "command", "command": "python scripts/pull_context.py" },
            { "type": "command", "command": "python scripts/pull_notes.py" }
        ]}
      ],
      "UserPromptSubmit": [
        { "hooks": [
            { "type": "command", "command": "python scripts/pull_context.py" }
        ]}
      ],
      "Stop": [
        { "hooks": [
            { "type": "command", "command": "python scripts/push_context.py" }
        ]}
      ]
    }
  }

SessionStart fires at chat open, so a brand new session already knows what
the other person did. UserPromptSubmit fires before every subsequent user
message, so a long-running session picks up updates the other person
posted five minutes ago too. Neither injection depends on the model
choosing to look, per the "deterministic hooks, not model judgment" rule
this feature is built around.

Environment (all three required for the hook to actually do anything; if
any is missing the script prints nothing and exits 0 so a Claude Code
session running without the brain wired up still starts cleanly):

  SUPABASE_URL   base URL of the team's Supabase project.
  SUPABASE_KEY   the project's anon public key.
  DTI_USER       this person's identity, used to filter this person's own
                 entries out of the pull so nobody re-injects their own
                 last turn. Falls back to the OS USERNAME (Windows) or
                 USER (Unix) if not explicitly set.

Optional:
  CLAUDE_BRAIN_STATE_DIR  where to keep last-pull timestamp files
                          (default: ~/.claude-brain).

Exit code policy: always 0. A Supabase project that is briefly unreachable
is a sync hiccup, not a session-blocker; the failure gets logged to stderr
and the next pull picks up whatever this one missed. This is a DELIBERATE
difference from notes.py's post_note (which raises loudly on failure to
avoid a decision silently vanishing): a missed turn summary is recoverable,
whereas a session that keeps breaking on brain hiccups is a worse product
than one that quietly runs on slightly stale context.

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


PULL_LIMIT = 100  # cap on how many turn summaries to inject in one pull;
                   # the state-file "since" filter usually keeps this tiny
                   # anyway, but a first pull on a busy day should not
                   # swallow the whole context window.


def _dti_user() -> str:
    """This reader's identity. Same fallback chain as push_context so both
    scripts agree on who "I" am without an extra env var."""
    return (os.environ.get("DTI_USER")
            or os.environ.get("USERNAME")
            or os.environ.get("USER")
            or "unknown")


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
        # first-run default: one hour ago, so a brand new session does not
        # pull the entire brain history on open.
        return time.time() - 3600.0


def _write_last_pull(user: str, ts: float) -> None:
    with open(_last_pull_path(user), "w") as f:
        f.write(str(ts))


def _digest(entries):
    """Format a list of turn summaries as a short plain-text block for
    context injection. Empty list returns empty string so the hook prints
    nothing (which Claude Code treats as "no injection this turn")."""
    if not entries:
        return ""
    entries = sorted(entries, key=lambda e: e.get("ts") or 0.0)
    lines = ["## Shared context (updates from your teammate)"]
    for e in entries:
        ts = e.get("ts") or 0.0
        stamp = time.strftime("%H:%M", time.localtime(ts))
        who = e.get("author") or "?"
        kind = e.get("kind") or "turn_summary"
        text = (e.get("text") or "").strip().replace("\n", " ")
        # defensive truncation; each turn summary is capped at ~400 chars
        # by push_context anyway, but a manually-inserted entry could be
        # long enough to swallow the window.
        if len(text) > 800:
            text = text[:800] + "..."
        lines.append(f"[{stamp}] {who} ({kind}): {text}")
    return "\n".join(lines) + "\n"


def _fetch(url: str, key: str, since: float, exclude_user: str) -> list:
    """GET the turn summaries newer than `since` and not written by
    `exclude_user`, oldest first. Raises on any HTTP or network failure;
    the caller decides how to handle it."""
    params = urllib.parse.urlencode({
        "select": "id,ts,session_id,author,kind,text",
        "ts": f"gt.{since}",
        "author": f"neq.{exclude_user}",
        "order": "ts.asc",
        "limit": str(PULL_LIMIT),
    })
    full = f"{url.rstrip('/')}/rest/v1/turn_summaries?{params}"
    req = urllib.request.Request(full, headers={
        "apikey": key,
        "Authorization": f"Bearer {key}",
    })
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8")) or []


def main() -> int:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        # not configured; do nothing quietly. A Claude Code session
        # without the brain wired up is a legitimate mode.
        return 0
    user = _dti_user()

    since = _read_last_pull(user)
    try:
        entries = _fetch(url, key, since, user)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError,
            ConnectionError) as exc:
        print(f"[pull_context] Supabase unreachable: {exc}", file=sys.stderr)
        return 0

    digest = _digest(entries)
    if digest:
        sys.stdout.write(digest)

    # update the last-pull marker only after a successful read, so a
    # transient failure does not lose the next window of updates.
    _write_last_pull(user, time.time())
    return 0


if __name__ == "__main__":
    sys.exit(main())
