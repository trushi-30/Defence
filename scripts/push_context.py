#!/usr/bin/env python3
"""
push_context.py - Claude Code Stop hook script that posts a short summary
of the turn that just finished to the shared brain, so the OTHER person's
next UserPromptSubmit pull picks it up automatically.

Wired into Stop in ~/.claude/settings.json (see pull_context.py for the
full snippet with all three hooks together).

The summary strategy is deliberately the CHEAP PAIR (section 6.3 of the
brief): take the last user message and the last assistant message,
truncate each to ~200 characters, post them verbatim. No extra API call,
no lossy compression, no cost per turn. "What did they actually say"
beats a paraphrased summary for two-person use where every entry is
short-lived anyway. Compression (a Haiku call to summarize a turn) is a
later upgrade to add only once turn volume is high enough that raw pairs
start crowding out useful context.

Environment (both required; if either is missing the script does nothing
and exits 0, matching pull_context.py's "not configured, quiet" mode):

  BRAIN_URL   base URL of the shared brain.
  BRAIN_USER  this person's identity.

Exit code policy: ALWAYS 0. A brief brain outage should never make a
person's turn look broken; the failure gets logged to stderr and the next
Stop hook will succeed. This is the same log-and-continue policy as
pull_context.py, and for the same reason: a missed turn summary is
recoverable, a session that keeps breaking on brain hiccups is not.

Uses stdlib only (urllib, json). No httpx dependency for hook run time.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


# Section 6.3 of the brief: about 200 characters per side. Enough to
# recognise the exchange, short enough that a chatty session does not
# blow past useful context after a few dozen turns.
TRUNCATE = 200


def _extract_content(msg) -> str:
    """
    Pull the plain-text content out of a Claude Code transcript record.
    Accepts a few shapes defensively (top-level content, nested under
    "message", or a list of {"text": ...} blocks) so a change to the
    transcript format does not silently produce empty summaries.
    """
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
    """
    Return the last user message text in the transcript file, or None if
    the file cannot be read. The Stop hook fires after the assistant
    turn, so the last user message in the transcript is the one that
    prompted this response.
    """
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
    url = os.environ.get("BRAIN_URL")
    user = os.environ.get("BRAIN_USER")
    if not url or not user:
        return 0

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

    body = json.dumps({"user": user, "kind": "turn_summary", "text": text,
                        "session_id": session_id}).encode("utf-8")
    req = urllib.request.Request(f"{url.rstrip('/')}/context", data=body,
                                  headers={"Content-Type": "application/json"},
                                  method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        print(f"[push_context] brain unreachable: {exc}", file=sys.stderr)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
