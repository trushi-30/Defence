"""
context.py - shared-brain context sync for two Claude Code sessions.

Where notes.py holds durable tagged facts (contacts, decisions, projects,
research), context.py holds the higher-frequency stream of what actually
happened in each session's turns: short summaries of the exchange that
just finished, so the OTHER person's next turn opens with that person
already in view without either Claude having to remember to ask.

This is the cross-chat sync feature powered by Claude Code hooks
(SessionStart, UserPromptSubmit, Stop), not by tool calls the model has to
choose. See scripts/pull_context.py (SessionStart + UserPromptSubmit),
scripts/push_context.py (Stop), and the working agreement in CLAUDE.md's
"Automatic cross-session context sync" section for how they wire up.

Two modes, chosen by whether DTI_BRAIN_URL is set:

  remote  (DTI_BRAIN_URL set)  post_context / get_context hit the /context
                               endpoints on the hosted REST brain (an
                               instance of rest_api.py that both people
                               can reach).
  local   (DTI_BRAIN_URL unset)  SQLite on this machine only. Fine for
                                 solo use; not shared.

The honesty discipline here is slightly different from notes.py's:
notes.py's post_note MUST raise if a note that was supposed to be shared
only landed locally (a lost decision is a real problem the team needs to
see). context.py's post_context also raises on a remote failure, but the
HOOK SCRIPTS that call it (pull_context.py, push_context.py) deliberately
absorb that failure and exit 0. Rationale: a missed turn summary is
recoverable (the next push succeeds and the next pull catches everything
in one go), whereas a session that breaks on every brain hiccup is a
worse product. See the Design note in each script.

Civilian only, like the rest of the platform. Notes are plain text and
carry no fidelity number; do not conflate this with the physics store.
"""

from __future__ import annotations

import os
import sqlite3
import time
from typing import List, Optional

from store import _default_store_dir

try:
    import httpx
    HAS_HTTPX = True
except Exception:  # pragma: no cover - exercised only without the optional dep
    HAS_HTTPX = False


def _context_db_path() -> str:
    return os.path.join(_default_store_dir(), "context.db")


CONTEXT_DB_PATH = _context_db_path()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS context_entries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         REAL    NOT NULL,
    user       TEXT    NOT NULL,
    kind       TEXT    NOT NULL DEFAULT 'turn_summary',
    text       TEXT    NOT NULL,
    session_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_context_ts   ON context_entries(ts);
CREATE INDEX IF NOT EXISTS idx_context_user ON context_entries(user);
CREATE INDEX IF NOT EXISTS idx_context_kind ON context_entries(kind);
"""

# Canonical entry kinds. Not enforced at the schema level (any string is
# accepted so a caller can add their own without a migration), but these
# four are the vocabulary the hook scripts and MCP tools use. Documenting
# in one place keeps the vocabulary discoverable.
KIND_TURN_SUMMARY = "turn_summary"   # posted by the Stop hook, one per turn
KIND_DECISION = "decision"           # a call worth persisting past a turn summary
KIND_FACT = "fact"                    # a fact worth persisting past a turn summary
KIND_MANUAL_NOTE = "manual_note"     # a person deliberately flags something


def _connect(db_path: str = CONTEXT_DB_PATH):
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    return con


# --- local storage, always available, no network ----------------------------
def local_post_context(user: str, kind: str, text: str,
                       session_id: Optional[str] = None,
                       db_path: Optional[str] = None) -> dict:
    """
    Write one context entry to the local SQLite store. Never touches the
    network. This is the function rest_api.py's /context POST endpoint
    calls; the REST server IS the shared brain (not a client of one), and
    always writes locally by design, exactly like notes.py's REST twin.
    """
    if db_path is None:
        db_path = CONTEXT_DB_PATH  # read at call time, not bound at import
    ts = time.time()
    con = _connect(db_path)
    with con:
        cur = con.execute(
            "INSERT INTO context_entries (ts, user, kind, text, session_id) "
            "VALUES (?,?,?,?,?)",
            (ts, user, kind, text, session_id),
        )
        entry_id = cur.lastrowid
    con.close()
    return {"ok": True, "id": entry_id, "ts": ts, "user": user, "kind": kind,
            "text": text, "session_id": session_id}


def local_get_context(since: Optional[float] = None,
                      user: Optional[str] = None,
                      exclude_user: Optional[str] = None,
                      db_path: Optional[str] = None) -> List[dict]:
    """
    Read context entries from the local SQLite store, optionally filtered
    to entries newer than a since timestamp, entries by exactly one user,
    or entries by everyone EXCEPT one user. The common pull case is
    exclude_user=<self>+since=<last_pull>, which reads "what did the other
    person do since I last checked" in one query.
    """
    if db_path is None:
        db_path = CONTEXT_DB_PATH
    con = _connect(db_path)
    query = "SELECT * FROM context_entries WHERE 1=1"
    params: list = []
    if since is not None:
        query += " AND ts>?"
        params.append(since)
    if user:
        query += " AND user=?"
        params.append(user)
    if exclude_user:
        query += " AND user<>?"
        params.append(exclude_user)
    query += " ORDER BY ts"
    rows = con.execute(query, params).fetchall()
    con.close()
    return [
        {"id": r["id"], "ts": r["ts"], "user": r["user"], "kind": r["kind"],
         "text": r["text"], "session_id": r["session_id"]}
        for r in rows
    ]


# --- remote client, only used when DTI_BRAIN_URL is set ---------------------
def brain_url() -> Optional[str]:
    """The shared REST brain's base URL, if configured."""
    url = os.environ.get("DTI_BRAIN_URL")
    return url.rstrip("/") if url else None


def _active_mode() -> str:
    """Which backend post_context / get_context / sync_status will use."""
    return "remote" if brain_url() else "local"


def sync_status() -> dict:
    """
    Report the honest current sync state: which mode this call would run
    in, and, for remote, whether the brain actually answers right now.
    Call this before trusting that a context entry has really reached the
    other person, not after.
    """
    mode = _active_mode()
    if mode == "local":
        return {"mode": "local", "url": None, "reachable": True,
                "note": "DTI_BRAIN_URL is not set; context lives on this "
                        "machine only and is not shared."}
    if not HAS_HTTPX:
        return {"mode": "remote-configured", "url": brain_url(),
                "reachable": False,
                "note": "remote brain is configured but httpx is not "
                        "installed. pip install httpx>=0.27."}
    url = brain_url()
    try:
        r = httpx.get(f"{url}/health", timeout=3.0)
        reachable = r.status_code == 200
    except Exception as exc:
        return {"mode": "remote", "url": url, "reachable": False,
                "note": f"remote brain unreachable: {exc}"}
    return {"mode": "remote", "url": url, "reachable": reachable,
            "note": "connected" if reachable
                    else "remote responded but not healthy"}


def post_context(user: str, kind: str, text: str,
                 session_id: Optional[str] = None) -> dict:
    """
    Post one context entry. Uses the remote brain if DTI_BRAIN_URL is set,
    else writes locally. Raises on a remote failure; the hook scripts
    intentionally swallow that failure and exit 0 (see their docstrings),
    but MCP callers and REST tests see it, so a real problem is visible.
    """
    if _active_mode() == "local":
        result = local_post_context(user, kind, text, session_id)
        result["mode"] = "local"
        return result
    if not HAS_HTTPX:
        raise RuntimeError(
            "remote brain configured (DTI_BRAIN_URL) but httpx is not "
            "installed. pip install httpx>=0.27, or unset DTI_BRAIN_URL "
            "to fall back to local-only writes on purpose."
        )
    url = brain_url()
    try:
        r = httpx.post(f"{url}/context",
                       json={"user": user, "kind": kind, "text": text,
                             "session_id": session_id}, timeout=5.0)
        r.raise_for_status()
    except Exception as exc:
        raise RuntimeError(
            f"could not reach the shared brain at {url}: {exc}. The entry "
            "was NOT saved locally either, because this caller was in "
            "remote mode; retry once the brain is reachable rather than "
            "assuming it went through."
        )
    result = r.json()
    result["mode"] = "remote"
    return result


def get_context(since: Optional[float] = None,
                user: Optional[str] = None,
                exclude_user: Optional[str] = None) -> dict:
    """
    Read context entries. Uses the remote brain if DTI_BRAIN_URL is set,
    else reads locally. Return shape is {"mode": ..., "entries": [...]}
    for symmetry with post_context.
    """
    if _active_mode() == "local":
        return {"mode": "local",
                "entries": local_get_context(since, user, exclude_user)}
    if not HAS_HTTPX:
        raise RuntimeError(
            "remote brain configured (DTI_BRAIN_URL) but httpx is not "
            "installed. pip install httpx>=0.27."
        )
    url = brain_url()
    params: dict = {}
    if since is not None:
        params["since"] = since
    if user:
        params["user"] = user
    if exclude_user:
        params["exclude_user"] = exclude_user
    try:
        r = httpx.get(f"{url}/context", params=params, timeout=5.0)
        r.raise_for_status()
    except Exception as exc:
        raise RuntimeError(f"could not reach the shared brain at {url}: {exc}")
    return {"mode": "remote", "entries": r.json().get("entries", [])}


if __name__ == "__main__":
    # smoke test: local mode only, never touches the network.
    if os.environ.get("DTI_BRAIN_URL"):
        print("DTI_BRAIN_URL is set; unset it to run this local smoke test.")
    else:
        smoke_db = os.path.join(_default_store_dir(), "_context_smoke.db")
        if os.path.exists(smoke_db):
            os.remove(smoke_db)
        local_post_context("alice", KIND_TURN_SUMMARY,
                           "confirmed the parcel preset for the demo",
                           session_id="s-1", db_path=smoke_db)
        local_post_context("bob", KIND_DECISION,
                           "switching client meeting to Thursday",
                           session_id="s-2", db_path=smoke_db)
        print("all:", local_get_context(db_path=smoke_db))
        print("since half a second ago:", local_get_context(
            since=time.time() - 0.5, db_path=smoke_db))
        print("only alice's:", local_get_context(
            user="alice", db_path=smoke_db))
        print("everyone but alice:", local_get_context(
            exclude_user="alice", db_path=smoke_db))
        print("sync status:", sync_status())
