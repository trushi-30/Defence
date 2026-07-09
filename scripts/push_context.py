#!/usr/bin/env python3
"""
push_context.py - Claude Code Stop hook script that inserts a short summary
of the turn that just finished into the Supabase turn_summaries table, so
the OTHER person's next UserPromptSubmit pull picks it up automatically.

Wired into Stop in .claude/settings.json (see pull_context.py for the full
snippet with all three hooks together).

The summary strategy is the CHEAP PAIR: take the last user message and the
last assistant message, truncate each to about 200 characters, insert them
verbatim. No extra API call, no lossy compression, no cost per turn. "What
did they actually say" beats a paraphrased summary for two-person use where
every entry is short-lived anyway. Compression (a Haiku call to summarize a
turn) is a later upgrade to add only once turn volume is high enough that
raw pairs start crowding out useful context.

Environment (all three required for the hook to actually do anything; if
any is missing the script does nothing and exits 0, matching
pull_context.py's "not configured, quiet" mode):

  SUPABASE_URL   base URL of the team's Supabase project.
  SUPABASE_KEY   the project's anon public key.
  DTI_USER       this person's identity, so the other person's pull can
                 filter this person's own turns out. Falls back to the OS
                 USERNAME (Windows) or USER (Unix) if not explicitly set,
                 so a teammate does not have to set an extra env var just
                 to be identifiable.

Exit code policy: ALWAYS 0. A brief Supabase outage should never make a
person's turn look broken; the failure gets logged to stderr and the next
Stop hook will succeed. Same log-and-continue policy as pull_context.py.

Uses stdlib only (urllib, json). No httpx dependency at hook run time.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


# About 200 characters per side. Enough to recognise the exchange, short
# enough that a chatty session does not blow past useful context after a
# few dozen turns.
TRUNCATE = 200


def _dti_user() -> str:
    """This person's identity for turn summaries. Explicit DTI_USER wins,
    then the OS-provided username, then 'unknown' as an honest fallback."""
    return (os.environ.get("DTI_USER")
            or os.environ.get("USERNAME")
            or os.environ.get("USER")
            or "unknown")


def _extract_content(msg) -> str:
    """Pull the plain-text content out of a Claude Code transcript record.
    Accepts a few shapes defensively (top-level content, nested under
    'message', or a list of {'text': ...} blocks) so a change to the
    transcript format does not silently produce empty summaries."""
    content = msg.get("content") or (msg.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict) and isinstance(c.get("text"), str):
                parts.append(c["text"])
        return " ".join(p for p in parts if p)
    return ""


def _read_last_user_message(transcript_path: str):
    """Return the last user message text in the transcript file, or None
    if the file cannot be read. The Stop hook fires after the assistant
    turn, so the last user message in the transcript is the one that
    prompted this response."""
    if not transcript_path or not os.path.exists(transcript_path):
        return None
    try:
        with open(transcript_path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        role = msg.get("role") or (msg.get("message") or {}).get("role")
        if role == "user":
            return _extract_content(msg)
    return None


def _truncate(text, n=TRUNCATE):
    text = (text or "").strip().replace("\n", " ")
    return text if len(text) <= n else text[:n] + "..."


def main() -> int:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        return 0
    user = _dti_user()

    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}

    session_id = payload.get("session_id")
    transcript_path = payload.get("transcript_path") or ""
    # The exact field name Claude Code uses for the assistant message has
    # varied across Stop hook payload versions; try both, fall back to
    # empty. Combined with the transcript read below, at least one side
    # of the pair is almost always populated in a real turn.
    last_assistant = (payload.get("last_assistant_message")
                      or payload.get("stop_hook_last_message")
                      or "")
    last_user = _read_last_user_message(transcript_path) or ""

    user_short = _truncate(last_user)
    asst_short = _truncate(last_assistant)
    if not user_short and not asst_short:
        # nothing worth posting (fresh session, empty transcript, whatever)
        return 0

    text = f"USER: {user_short}\nCLAUDE: {asst_short}"

    body = json.dumps({
        "session_id": session_id,
        "author": user,
        "kind": "turn_summary",
        "text": text,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{url.rstrip('/')}/rest/v1/turn_summaries",
        data=body,
        headers={
            "Content-Type": "application/json",
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Prefer": "return=minimal",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        print(f"[push_context] Supabase unreachable: {exc}", file=sys.stderr)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
