"""
notes.py - the cross-chat context layer: one shared notes board every
teammate's MCP server can read from and write to.

Everything else in this codebase (store.py, events.py) is per-run physics
data, scoped to one design evaluation. Notes are different: short, dated,
plain-text facts a team wants every teammate's Claude to already know before
it answers ("we decided X", "client Y wants Z", "run r42 is the one we're
shipping"). This module is the honest, minimal version of that.

Four modes, chosen by what is configured in the environment, checked in this
order:

  supabase    (SUPABASE_URL and SUPABASE_KEY set)  Notes are written to and
                          read from a Supabase project's notes table over its
                          auto-generated PostgREST endpoint. Recommended when
                          the team wants a shared brain without hosting a
                          server themselves and does not need Slack's
                          human-readable channel history. The anon key is
                          treated as a shared team secret (see the Supabase
                          setup in CLAUDE.md).

  slack       (SLACK_BOT_TOKEN and SLACK_CHANNEL_ID set, Supabase not
              configured)  Notes are posted to and read from a Slack channel.
                          Use this when the team already lives in Slack and
                          wants the channel itself to double as scrollable
                          history a person can read.

  remote      (DTI_BRAIN_URL set, and neither Supabase nor Slack is
              configured)  Notes are read from and written to the /notes
                          endpoints of a self-hosted drone-dti REST API
                          instance. Use this if the team wants their own
                          server rather than a hosted database.

  local-only  (none of the above set, the default)  Notes live in a SQLite
                          file on this machine only. Nothing is shared. Fine
                          for solo use, useless as a team sync.

The honesty discipline that runs through the rest of this codebase (never
claim a number is more trustworthy than its fidelity) applies here too, just
translated: never claim a note is shared when it only landed locally. Every
write and read reports which mode it actually ran in and, in slack/remote
mode, whether the brain was actually reachable. If the shared-mode call fails,
this module does NOT silently fall back to writing locally and calling it
done. A note that was supposed to be shared but only landed on one laptop is
worse than an honest error, because the rest of the team will act as if
everyone saw it.

In Slack mode, two tags get routed to a separate channel instead of the main
one: "research" (a quick finding) and "research-writeup" (a longer analysis).
Set SLACK_RESEARCH_CHANNEL_ID to that channel's ID. get_research() reads
everything posted there regardless of which of the two tags it used. If
SLACK_RESEARCH_CHANNEL_ID is not set, research notes fall back to posting in
the main channel rather than failing, and sync_status says so.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from typing import List, Optional

from store import _default_store_dir

try:
    import httpx
    HAS_HTTPX = True
except Exception:  # pragma: no cover - exercised only without the optional dep
    HAS_HTTPX = False


SLACK_API = "https://slack.com/api"


def _notes_db_path() -> str:
    return os.path.join(_default_store_dir(), "notes.db")


NOTES_DB_PATH = _notes_db_path()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       REAL    NOT NULL,
    author   TEXT    NOT NULL,
    tag      TEXT    NOT NULL DEFAULT 'general',
    text     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_tag ON notes(tag);
CREATE INDEX IF NOT EXISTS idx_notes_ts  ON notes(ts);
"""


def _connect(db_path: str = NOTES_DB_PATH):
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    return con


# --- local storage, always available, no network ----------------------------
def local_post_note(text: str, tag: str = "general", author: str = "unknown",
                     db_path: Optional[str] = None) -> dict:
    """Write one note to the local SQLite notes board. Never touches the network."""
    if db_path is None:
        db_path = NOTES_DB_PATH  # read at call time, not bound at import time
    ts = time.time()
    con = _connect(db_path)
    with con:
        con.execute(
            "INSERT INTO notes (ts, author, tag, text) VALUES (?,?,?,?)",
            (ts, author, tag, text),
        )
    con.close()
    return {"ok": True, "ts": ts, "author": author, "tag": tag, "text": text}


def local_get_notes(tag: Optional[str] = None, since: Optional[float] = None,
                     db_path: Optional[str] = None) -> List[dict]:
    """Read notes from the local SQLite notes board. Never touches the network."""
    if db_path is None:
        db_path = NOTES_DB_PATH  # read at call time, not bound at import time
    con = _connect(db_path)
    query = "SELECT * FROM notes WHERE 1=1"
    params: list = []
    if tag:
        query += " AND tag=?"
        params.append(tag)
    if since:
        query += " AND ts>?"
        params.append(since)
    query += " ORDER BY ts"
    rows = con.execute(query, params).fetchall()
    con.close()
    return [
        {"id": r["id"], "ts": r["ts"], "author": r["author"], "tag": r["tag"],
         "text": r["text"]}
        for r in rows
    ]


# --- remote sync via a hosted drone-dti REST instance ------------------------
def brain_url() -> Optional[str]:
    """The shared REST brain's base URL, if configured. Ignored when Supabase
    or Slack is configured; those take priority as the simpler, no-server-to-
    host options."""
    url = os.environ.get("DTI_BRAIN_URL")
    return url.rstrip("/") if url else None


# --- Supabase as the shared brain: hosted Postgres, no server to run ---------
# Supabase gives a hosted Postgres with an auto-generated PostgREST endpoint at
# <SUPABASE_URL>/rest/v1/<table>. The team stores notes in a single "notes"
# table (columns: id bigserial, ts double precision, author text, tag text,
# text text) and every teammate's Claude reads and writes it directly using
# the project's anon key. See CLAUDE.md's "Supabase setup" for the SQL and the
# click-by-click.
#
# Access model: the anon key is treated as a shared team secret. Row-level
# security on the notes table is expected to be OFF (or an open policy) so
# every teammate can read and write with the same key. That is deliberately
# simple, not deliberately safe: anyone who gets the anon key gets full read
# and write on the notes table, so it should be shared like a password, not
# checked into a public repo.


def supabase_configured() -> bool:
    """True if SUPABASE_URL and SUPABASE_KEY are both set."""
    return bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_KEY"))


def supabase_url() -> Optional[str]:
    """The Supabase project's REST base URL, if configured (trailing slash
    stripped so we can concatenate paths cleanly)."""
    url = os.environ.get("SUPABASE_URL")
    return url.rstrip("/") if url else None


def _supabase_headers(prefer_representation: bool = False) -> dict:
    key = os.environ["SUPABASE_KEY"]
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer_representation:
        # ask PostgREST to return the inserted row so we can hand back the
        # database-assigned id and canonical ts to the caller.
        headers["Prefer"] = "return=representation"
    return headers


def _supabase_post_note(text: str, tag: str, author: str) -> dict:
    ts = time.time()
    url = supabase_url()
    r = httpx.post(f"{url}/rest/v1/notes",
                    headers=_supabase_headers(prefer_representation=True),
                    json={"ts": ts, "author": author, "tag": tag, "text": text},
                    timeout=5.0)
    r.raise_for_status()
    body = r.json()
    row = body[0] if isinstance(body, list) and body else (body or {})
    return {"ok": True, "id": row.get("id"), "ts": float(row.get("ts", ts)),
            "author": row.get("author", author), "tag": row.get("tag", tag),
            "text": row.get("text", text), "mode": "supabase"}


def _supabase_get_notes(tag: Optional[str] = None,
                         since: Optional[float] = None) -> List[dict]:
    url = supabase_url()
    params = {"select": "id,ts,author,tag,text", "order": "ts.asc",
              "limit": "200"}
    if tag:
        params["tag"] = f"eq.{tag}"
    if since:
        params["ts"] = f"gt.{since}"
    r = httpx.get(f"{url}/rest/v1/notes",
                   headers=_supabase_headers(), params=params, timeout=5.0)
    r.raise_for_status()
    rows = r.json() or []
    return [{"id": row["id"], "ts": float(row["ts"]),
              "author": row["author"], "tag": row["tag"],
              "text": row["text"]}
             for row in rows]


# --- Slack as the shared brain: no hosting required --------------------------
# Requires a Slack app with a bot token that has chat:write and
# channels:history (or groups:history for a private channel) scopes, invited
# into the channel notes should live in. Notes are posted as a small fixed
# format so get_notes can parse them back out of the channel's real message
# history: "*[tag]* _author_: text". Anything in the channel that does not
# match that format (normal human chatter) is skipped by get_notes, not
# raised as an error, so the channel can double as a real conversation too.
_NOTE_PATTERN = re.compile(
    r"^\*\[(?P<tag>[^\]]+)\]\*\s+_(?P<author>[^_]+)_:\s*(?P<text>.*)$", re.DOTALL
)


def slack_configured() -> bool:
    """True if SLACK_BOT_TOKEN and SLACK_CHANNEL_ID are both set."""
    return bool(os.environ.get("SLACK_BOT_TOKEN") and os.environ.get("SLACK_CHANNEL_ID"))


def _slack_headers() -> dict:
    return {"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"}


# Tags routed to a channel other than the default. Right now this is just
# research, which gets its own channel (SLACK_RESEARCH_CHANNEL_ID) so a
# research thread does not bury the contacts/decisions/projects channel and
# vice versa. Add more tag-to-channel mappings here the same way if the team
# wants another dedicated channel later.
_TAG_CHANNEL_ENV = {
    "research": "SLACK_RESEARCH_CHANNEL_ID",
    "research-writeup": "SLACK_RESEARCH_CHANNEL_ID",
}


def _channel_for_tag(tag: str) -> str:
    """
    Which Slack channel a given tag's notes live in. Falls back to the default
    channel (SLACK_CHANNEL_ID) if a tag names a dedicated channel env var that
    is not actually set, so a half-configured research channel degrades to
    "everything lands in the main channel" instead of failing outright.
    """
    env_name = _TAG_CHANNEL_ENV.get(tag)
    if env_name:
        channel = os.environ.get(env_name)
        if channel:
            return channel
    return os.environ["SLACK_CHANNEL_ID"]


def research_channel_configured() -> bool:
    """True if a dedicated research channel is set up (not just falling back
    to the default channel)."""
    return bool(os.environ.get("SLACK_RESEARCH_CHANNEL_ID"))


def _slack_post_note(text: str, tag: str, author: str) -> dict:
    channel = _channel_for_tag(tag)
    message = f"*[{tag}]* _{author}_: {text}"
    r = httpx.post(f"{SLACK_API}/chat.postMessage", headers=_slack_headers(),
                    json={"channel": channel, "text": message}, timeout=5.0)
    r.raise_for_status()
    body = r.json()
    if not body.get("ok"):
        raise RuntimeError(f"Slack rejected the note: {body.get('error')}")
    return {"ok": True, "ts": float(body["ts"]), "channel": body["channel"],
            "tag": tag, "author": author, "text": text, "mode": "slack"}


def _slack_get_notes(tag: Optional[str] = None, since: Optional[float] = None,
                      channel: Optional[str] = None) -> List[dict]:
    """
    Read notes back out of Slack. If `channel` is given explicitly, that
    channel's whole history is read and then filtered by `tag` if one was
    given (this is how get_research reads everything in the research channel
    regardless of which research tag posted it). If `channel` is not given,
    the channel is resolved from `tag` the same way post_note picked it, so
    get_notes(tag="research") reads the research channel automatically.
    """
    if channel is None:
        channel = _channel_for_tag(tag) if tag else os.environ["SLACK_CHANNEL_ID"]

    params: dict = {"channel": channel, "limit": 200}
    if since:
        params["oldest"] = str(since)
    r = httpx.get(f"{SLACK_API}/conversations.history", headers=_slack_headers(),
                   params=params, timeout=5.0)
    r.raise_for_status()
    body = r.json()
    if not body.get("ok"):
        raise RuntimeError(f"Slack rejected the read: {body.get('error')}")

    notes = []
    for msg in reversed(body.get("messages", [])):  # Slack returns newest first
        m = _NOTE_PATTERN.match(msg.get("text", ""))
        if not m:
            continue  # ordinary channel chatter, not one of our notes
        parsed_tag = m.group("tag")
        if tag and parsed_tag != tag:
            continue
        notes.append({"id": msg["ts"], "ts": float(msg["ts"]),
                       "author": m.group("author"), "tag": parsed_tag,
                       "text": m.group("text")})
    return notes


def _active_mode() -> str:
    """Which backend post_note/get_notes/sync_status will actually use, in
    priority order: supabase, then slack, then remote REST, then local-only.
    Supabase wins when configured because it is the recommended default for
    a team that does not want to host a server; a teammate mid-migration who
    still has Slack env vars set will silently move over to Supabase, which is
    the intended behavior."""
    if supabase_configured():
        return "supabase"
    if slack_configured():
        return "slack"
    if brain_url():
        return "remote"
    return "local-only"


def sync_status() -> dict:
    """
    Report the honest current sync state: which mode this call would run in,
    and, for slack/remote, whether the brain actually answers right now. Call
    this before trusting that a note has really reached the team, not after.
    """
    mode = _active_mode()

    if mode == "local-only":
        return {"mode": "local-only", "url": None, "reachable": None,
                "note": "Neither SLACK_BOT_TOKEN/SLACK_CHANNEL_ID nor "
                        "DTI_BRAIN_URL is set. Notes stay on this machine only."}

    if not HAS_HTTPX:
        return {"mode": f"{mode}-configured", "url": None, "reachable": False,
                "note": "httpx is not installed, so the shared brain cannot be "
                        "reached even though it is configured. pip install httpx>=0.27"}

    if mode == "supabase":
        url = supabase_url()
        try:
            r = httpx.get(f"{url}/rest/v1/notes",
                           headers=_supabase_headers(),
                           params={"select": "id", "limit": "1"}, timeout=3.0)
            reachable = r.status_code == 200
            if reachable:
                note = "connected to Supabase, notes table reachable"
            else:
                note = (f"Supabase responded with HTTP {r.status_code}; the "
                        "notes table may not exist yet, or the anon key is "
                        "missing the select/insert grants. See CLAUDE.md's "
                        "Supabase setup section.")
        except Exception as exc:
            reachable = False
            note = f"Supabase unreachable: {exc}"
        return {"mode": "supabase", "url": url, "reachable": reachable,
                "note": note}

    if mode == "slack":
        channel = os.environ["SLACK_CHANNEL_ID"]
        try:
            r = httpx.get(f"{SLACK_API}/auth.test", headers=_slack_headers(), timeout=3.0)
            body = r.json()
            reachable = bool(body.get("ok"))
            note = (f"connected to Slack as {body.get('user', '?')}" if reachable
                    else f"Slack auth failed: {body.get('error')}")
        except Exception as exc:
            reachable, note = False, f"Slack unreachable: {exc}"

        research_channel = os.environ.get("SLACK_RESEARCH_CHANNEL_ID")
        if research_channel:
            note += f", research channel {research_channel} configured"
        else:
            note += ", no dedicated research channel, research notes fall back to the main channel"

        return {"mode": "slack", "url": f"slack channel {channel}",
                "reachable": reachable,
                "research_channel": research_channel, "note": note}

    # mode == "remote"
    url = brain_url()
    try:
        r = httpx.get(f"{url}/health", timeout=3.0)
        reachable = r.status_code == 200
    except Exception as exc:
        return {"mode": "remote", "url": url, "reachable": False,
                "note": f"remote brain unreachable: {exc}"}
    return {"mode": "remote", "url": url, "reachable": reachable,
            "note": "connected" if reachable else "remote responded but not healthy"}


def get_research(since: Optional[float] = None) -> dict:
    """
    Read everything in the research channel, both quick research notes and
    longer research writeups, regardless of which of the two tags posted
    each one. Only meaningful in Slack mode, which has a real dedicated
    channel; in supabase/remote/local-only mode this is the same as
    get_notes(tag="research") plus get_notes(tag="research-writeup") combined,
    since none of those backends has a separate channel concept, only tags.
    """
    mode = _active_mode()

    if mode == "slack":
        if not HAS_HTTPX:
            raise RuntimeError(
                "slack is configured but httpx is not installed, so research "
                "notes cannot be read. pip install httpx>=0.27."
            )
        channel = os.environ.get("SLACK_RESEARCH_CHANNEL_ID") or os.environ["SLACK_CHANNEL_ID"]
        try:
            notes = _slack_get_notes(tag=None, since=since, channel=channel)
        except Exception as exc:
            raise RuntimeError(f"could not read research notes from Slack: {exc}")
        return {"mode": "slack", "channel": channel, "notes": notes}

    # supabase, remote, or local-only: no separate channel, so merge the two
    # research tags. The mode field on the result echoes whichever backend
    # actually ran, so a caller can still tell them apart.
    quick = get_notes(tag="research", since=since)
    writeups = get_notes(tag="research-writeup", since=since)
    merged = sorted(quick["notes"] + writeups["notes"], key=lambda n: n["ts"])
    return {"mode": quick["mode"], "channel": None, "notes": merged}


def post_note(text: str, tag: str = "general", author: str = "unknown") -> dict:
    """
    Post a note. Uses Slack if configured, else the remote REST brain if
    DTI_BRAIN_URL is set, else writes locally and says so plainly. Raises
    rather than pretending a shared write succeeded when it did not, because a
    note that silently landed on one laptop instead of the shared brain is the
    exact failure this module exists to prevent.
    """
    mode = _active_mode()

    if mode == "local-only":
        result = local_post_note(text, tag, author)
        result["mode"] = "local-only"
        return result

    if not HAS_HTTPX:
        raise RuntimeError(
            f"{mode} is configured but httpx is not installed, so this note "
            "cannot reach the shared brain. pip install httpx>=0.27, or unset "
            "the relevant environment variables to write locally on purpose."
        )

    if mode == "supabase":
        try:
            return _supabase_post_note(text, tag, author)
        except Exception as exc:
            raise RuntimeError(
                f"could not post to Supabase: {exc}. The note was NOT saved "
                "anywhere, local or shared, so retry once Supabase is "
                "reachable rather than assuming it went through."
            )

    if mode == "slack":
        try:
            return _slack_post_note(text, tag, author)
        except Exception as exc:
            raise RuntimeError(
                f"could not post to Slack: {exc}. The note was NOT saved "
                "anywhere, local or shared, so retry once Slack is reachable "
                "rather than assuming it went through."
            )

    # mode == "remote"
    url = brain_url()
    try:
        r = httpx.post(f"{url}/notes", json={"text": text, "tag": tag, "author": author},
                        timeout=5.0)
        r.raise_for_status()
    except Exception as exc:
        raise RuntimeError(
            f"could not reach the shared brain at {url}: {exc}. "
            "The note was NOT saved anywhere, local or remote, so retry once "
            "the brain is reachable rather than assuming it went through."
        )
    result = r.json()
    result["mode"] = "remote"
    return result


def get_notes(tag: Optional[str] = None, since: Optional[float] = None) -> dict:
    """
    Read notes. Uses Slack if configured, else the remote REST brain if
    DTI_BRAIN_URL is set, else reads the local board and says so plainly.
    """
    mode = _active_mode()

    if mode == "local-only":
        return {"mode": "local-only", "notes": local_get_notes(tag, since)}

    if not HAS_HTTPX:
        raise RuntimeError(
            f"{mode} is configured but httpx is not installed, so notes cannot "
            "be read from the shared brain. pip install httpx>=0.27."
        )

    if mode == "supabase":
        try:
            return {"mode": "supabase",
                     "notes": _supabase_get_notes(tag, since)}
        except Exception as exc:
            raise RuntimeError(f"could not read notes from Supabase: {exc}")

    if mode == "slack":
        try:
            return {"mode": "slack", "notes": _slack_get_notes(tag, since)}
        except Exception as exc:
            raise RuntimeError(f"could not read notes from Slack: {exc}")

    # mode == "remote"
    url = brain_url()
    params = {}
    if tag:
        params["tag"] = tag
    if since:
        params["since"] = since
    try:
        r = httpx.get(f"{url}/notes", params=params, timeout=5.0)
        r.raise_for_status()
    except Exception as exc:
        raise RuntimeError(f"could not reach the shared brain at {url}: {exc}")
    return {"mode": "remote", "notes": r.json().get("notes", [])}


if __name__ == "__main__":
    # smoke test: local mode only, never touches the network
    if (os.environ.get("SUPABASE_URL") or os.environ.get("DTI_BRAIN_URL")
            or os.environ.get("SLACK_BOT_TOKEN")):
        print("A shared brain is configured (SUPABASE_URL, DTI_BRAIN_URL, or "
              "SLACK_BOT_TOKEN); unset it to run this local smoke test.")
    else:
        smoke_db = os.path.join(_default_store_dir(), "_notes_smoke.db")
        if os.path.exists(smoke_db):
            os.remove(smoke_db)
        local_post_note("smoke test note", tag="test", author="notes.py",
                         db_path=smoke_db)
        print("local notes:", local_get_notes(db_path=smoke_db))
        print("sync status:", sync_status())
