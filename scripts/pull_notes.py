#!/usr/bin/env python3
"""
pull_notes.py - Claude Code hook script that pulls the current state of the
Supabase shared-brain notes table and prints it to stdout, where Claude Code
injects it into the next turn's context automatically.

Wired into SessionStart in .claude/settings.json so a brand new session
already knows every fact the team has decided to record (contacts,
decisions, projects, glossary, run pointers, research). This is deliberately
NOT wired into UserPromptSubmit: notes are a small, curated stream that
changes infrequently, so pulling the whole state at session open is enough,
and re-pulling on every keystroke would burn tokens for no gain. If a user
wants fresh notes mid-session they can call the get_notes MCP tool.

Environment (both required for the hook to actually do anything; if either
is missing the script prints nothing and exits 0 so a Claude Code session
running without Supabase wired up still starts cleanly):

  SUPABASE_URL   base URL of the team's Supabase project.
  SUPABASE_KEY   the project's anon public key.

Exit code policy: always 0, matching pull_context.py. A brain that is
briefly unreachable is a sync hiccup, not a session-blocker; the failure
gets logged to stderr and the next session-open picks up whatever this one
missed. This is a DELIBERATE difference from notes.py's post_note (which
raises loudly on failure so a decision does not silently vanish): a missed
context injection on session open is recoverable by asking the assistant
to call get_notes, whereas a Claude Code session that keeps breaking on
brain hiccups is a worse product than one that quietly runs on slightly
stale context.

Uses stdlib only (urllib, json), same as pull_context.py, so a Claude Code
session with no venv or no extra deps still runs the hook. This
deliberately does not go through notes.py (which needs httpx) for the same
reason.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


NOTES_LIMIT = 100  # cap on how many notes to inject; the brain is curated
                    # so this is normally the whole thing, but a runaway
                    # brain does not get to swallow the whole context window.


def _fetch_notes(url: str, key: str) -> list:
    """GET the last NOTES_LIMIT notes from the Supabase notes table, newest
    first. Raises on any HTTP or network failure; the caller decides how to
    handle it (this script always swallows and prints nothing)."""
    params = urllib.parse.urlencode({
        "select": "id,ts,author,tag,text",
        "order": "ts.desc",
        "limit": str(NOTES_LIMIT),
    })
    full = f"{url.rstrip('/')}/rest/v1/notes?{params}"
    req = urllib.request.Request(full, headers={
        "apikey": key,
        "Authorization": f"Bearer {key}",
    })
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8")) or []


def _digest(notes: list) -> str:
    """Format the notes as a short plain-text block for context injection.
    Empty list returns empty string so the hook prints nothing (which
    Claude Code treats as "no injection this turn"). Notes are emitted
    oldest-first so the assistant reads them in the order the team wrote
    them, even though the API hands them back newest-first."""
    if not notes:
        return ""
    notes = sorted(notes, key=lambda n: n.get("ts") or 0.0)
    lines = ["## Shared team brain (Supabase notes)"]
    for n in notes:
        ts = n.get("ts") or 0.0
        stamp = time.strftime("%m-%d %H:%M", time.localtime(ts))
        who = n.get("author") or "?"
        tag = n.get("tag") or "general"
        text = (n.get("text") or "").strip().replace("\n", " ")
        # defensive truncation so one huge writeup does not swallow the
        # window; the assistant can always call get_notes for the full text.
        if len(text) > 800:
            text = text[:800] + "..."
        lines.append(f"[{stamp}] {tag} @ {who}: {text}")
    return "\n".join(lines) + "\n"


def main() -> int:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        # Supabase not configured; do nothing quietly. A Claude Code session
        # in Slack mode, remote mode, or local-only mode is a legitimate mode
        # and should not print a stderr warning on every session open.
        return 0

    try:
        notes = _fetch_notes(url, key)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError,
            ConnectionError) as exc:
        print(f"[pull_notes] Supabase unreachable: {exc}", file=sys.stderr)
        return 0

    digest = _digest(notes)
    if digest:
        sys.stdout.write(digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
