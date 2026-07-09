"""
test_hook_scripts.py - the two Claude Code hook scripts that make the
shared context stream automatic.

pull_context.py fires on SessionStart and UserPromptSubmit; it prints a
short digest of the OTHER person's recent entries to stdout, which Claude
Code injects into the next turn's context. push_context.py fires on Stop;
it POSTs a short USER/CLAUDE pair summarising the turn that just finished.

Both scripts import stdlib only (urllib, json) so a Claude Code session
with no venv still runs the hook, so these tests load them by file path
via importlib rather than by module import. The scripts also always exit 0
on a brain failure (deliberate, see their docstrings), so the tests confirm
that policy rather than assert-failing on it.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"


def _load(script_name: str):
    """Load a scripts/*.py file as a module by path (stdlib-only scripts,
    not on sys.path)."""
    path = SCRIPTS / script_name
    spec = importlib.util.spec_from_file_location(script_name.replace(".py", ""),
                                                    path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- pull_context.py --------------------------------------------------------
def test_pull_context_exits_quiet_when_env_missing(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    mod = _load("pull_context.py")
    rc = mod.main()
    assert rc == 0
    assert capsys.readouterr().out == ""


def test_pull_context_prints_digest_and_updates_state(monkeypatch, tmp_path,
                                                      capsys):
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_USER", "trushi")
    monkeypatch.setenv("CLAUDE_BRAIN_STATE_DIR", str(tmp_path))
    mod = _load("pull_context.py")

    entries = [
        {"id": 1, "ts": time.time(), "author": "bob", "kind": "turn_summary",
         "text": "checked the parcel preset hovers at TWR 1.2"},
        {"id": 2, "ts": time.time(), "author": "bob", "kind": "decision",
         "text": "using the poor preset for demo baselines"},
    ]

    class _FakeResp:
        def read(self): return json.dumps(entries).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_urlopen(req, timeout=5):
        # PostgREST filter syntax: ts=gt.<since> and author=neq.<user>.
        # Confirm both filters land plus the auth headers ride along.
        url = req.full_url
        assert "ts=gt." in url
        assert "author=neq.trushi" in url
        assert "/rest/v1/turn_summaries" in url
        assert req.headers["Apikey"] == "anon-key"
        assert req.headers["Authorization"] == "Bearer anon-key"
        return _FakeResp()

    monkeypatch.setattr(mod.urllib.request, "urlopen", _fake_urlopen)

    rc = mod.main()
    assert rc == 0
    out = capsys.readouterr().out
    assert "Shared context" in out
    assert "TWR 1.2" in out
    assert "decision" in out

    # last-pull marker is written on a successful read so the NEXT pull's
    # since= is the timestamp of this one, not the earlier default.
    state_file = tmp_path / "trushi_last_pull"
    assert state_file.exists()
    assert float(state_file.read_text()) > 0


def test_pull_context_silent_on_supabase_error_and_state_not_advanced(
        monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_USER", "trushi")
    monkeypatch.setenv("CLAUDE_BRAIN_STATE_DIR", str(tmp_path))
    mod = _load("pull_context.py")

    def _boom(*a, **kw):
        raise mod.urllib.error.URLError("supabase down")

    monkeypatch.setattr(mod.urllib.request, "urlopen", _boom)

    rc = mod.main()
    # exit 0 by policy: a session must not break on a Supabase hiccup.
    assert rc == 0
    # nothing injected into the model's context this turn.
    assert capsys.readouterr().out == ""
    # state file NOT written; the next pull will re-fetch this window.
    assert not (tmp_path / "trushi_last_pull").exists()


def test_pull_context_first_run_pulls_last_hour(monkeypatch, tmp_path):
    """No state file yet means _read_last_pull returns "1 hour ago", not
    "epoch". Otherwise a first-run session would pull the entire history
    of turn_summaries into its context window."""
    monkeypatch.setenv("CLAUDE_BRAIN_STATE_DIR", str(tmp_path))
    mod = _load("pull_context.py")
    since = mod._read_last_pull("trushi")
    now = time.time()
    assert (now - 3700) <= since <= (now - 3500)


def test_pull_context_state_filename_sanitises_user(monkeypatch, tmp_path):
    """A user identity with slashes or spaces must not escape the state
    dir. The script flattens anything non-alnum to underscore."""
    monkeypatch.setenv("CLAUDE_BRAIN_STATE_DIR", str(tmp_path))
    mod = _load("pull_context.py")
    path = mod._last_pull_path("../evil/user name")
    assert Path(path).parent == tmp_path
    assert "/" not in Path(path).name
    assert "\\" not in Path(path).name


def test_pull_context_digest_truncates_huge_entries():
    """A giant transcript should not swallow the whole context window;
    the digest truncates each entry to 800 chars."""
    mod = _load("pull_context.py")
    huge = "x" * 5000
    out = mod._digest([{"ts": time.time(), "author": "bob",
                        "kind": "turn_summary", "text": huge}])
    # header line + one entry line
    lines = [l for l in out.splitlines() if l]
    assert len(lines) == 2
    assert "..." in lines[1]
    assert len(lines[1]) < 900  # 800 payload + prefix + ellipsis


def test_pull_context_digest_sorts_oldest_first():
    """Even if the API hands rows back out of order, the digest sorts by
    ts ascending so the assistant reads them chronologically."""
    mod = _load("pull_context.py")
    out = mod._digest([
        {"ts": 200.0, "author": "bob", "kind": "turn_summary", "text": "later"},
        {"ts": 100.0, "author": "bob", "kind": "turn_summary", "text": "earlier"},
    ])
    assert out.index("earlier") < out.index("later")


def test_pull_context_dti_user_falls_back_to_username(monkeypatch):
    """If DTI_USER is not set, the OS-provided USERNAME (Windows) or USER
    (Unix) is used, so a teammate does not need to configure an extra env
    var just to be identifiable."""
    monkeypatch.delenv("DTI_USER", raising=False)
    monkeypatch.setenv("USERNAME", "trush")
    mod = _load("pull_context.py")
    assert mod._dti_user() == "trush"


# --- push_context.py --------------------------------------------------------
def test_push_context_exits_quiet_when_env_missing(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    mod = _load("push_context.py")
    with patch("sys.stdin", io.StringIO("{}")):
        rc = mod.main()
    assert rc == 0


def test_push_context_inserts_truncated_user_and_assistant_pair(
        monkeypatch, tmp_path):
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_USER", "trushi")
    mod = _load("push_context.py")

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"role": "user", "content": "please run the parcel preset"})
        + "\n"
    )

    payload = {
        "session_id": "s-42",
        "transcript_path": str(transcript),
        "last_assistant_message": "ran it, TWR 1.2, hovers cleanly",
    }

    posted = {}

    class _FakeResp:
        def read(self): return b""
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_urlopen(req, timeout=5):
        posted["url"] = req.full_url
        posted["headers"] = dict(req.headers)
        posted["body"] = json.loads(req.data.decode("utf-8"))
        posted["method"] = req.get_method()
        return _FakeResp()

    monkeypatch.setattr(mod.urllib.request, "urlopen", _fake_urlopen)
    with patch("sys.stdin", io.StringIO(json.dumps(payload))):
        rc = mod.main()
    assert rc == 0
    assert posted["method"] == "POST"
    assert posted["url"] == "https://demo.supabase.co/rest/v1/turn_summaries"
    assert posted["headers"]["Apikey"] == "anon-key"
    assert posted["headers"]["Authorization"] == "Bearer anon-key"
    body = posted["body"]
    assert body["author"] == "trushi"
    assert body["kind"] == "turn_summary"
    assert body["session_id"] == "s-42"
    assert "USER: please run the parcel preset" in body["text"]
    assert "CLAUDE: ran it, TWR 1.2, hovers cleanly" in body["text"]


def test_push_context_falls_back_to_stop_hook_last_message(
        monkeypatch, tmp_path):
    """The Stop hook payload field name has varied across Claude Code
    versions; when last_assistant_message is missing, stop_hook_last_message
    is used instead."""
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_USER", "trushi")
    mod = _load("push_context.py")

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"role": "user", "content": "hey"}) + "\n")

    payload = {"transcript_path": str(transcript),
               "stop_hook_last_message": "the fallback field wins"}
    posted = {}

    class _FakeResp:
        def read(self): return b""
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_urlopen(req, timeout=5):
        posted["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr(mod.urllib.request, "urlopen", _fake_urlopen)
    with patch("sys.stdin", io.StringIO(json.dumps(payload))):
        mod.main()
    assert "CLAUDE: the fallback field wins" in posted["body"]["text"]


def test_push_context_truncates_long_messages():
    mod = _load("push_context.py")
    huge = "x" * 5000
    out = mod._truncate(huge)
    assert out.endswith("...")
    assert len(out) <= mod.TRUNCATE + 3


def test_push_context_extracts_content_from_message_wrapper():
    """The last user message record's role/content may be nested under
    'message' rather than at top-level, depending on Claude Code's
    transcript format. Extractor accepts both."""
    mod = _load("push_context.py")
    nested = {"message": {"role": "user", "content": "nested content"}}
    assert mod._extract_content(nested) == "nested content"

    listform = {"message": {"role": "user",
                             "content": [{"text": "block one"},
                                         {"text": "block two"}]}}
    assert "block one" in mod._extract_content(listform)
    assert "block two" in mod._extract_content(listform)


def test_push_context_skips_when_transcript_empty_and_no_assistant_field(
        monkeypatch, tmp_path):
    """A fresh session with an empty transcript and no assistant text
    (nothing worth posting) should exit 0 without POSTing."""
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_USER", "trushi")
    mod = _load("push_context.py")

    called = {"n": 0}

    def _boom(*a, **kw):
        called["n"] += 1
        raise AssertionError("should not have hit Supabase")

    monkeypatch.setattr(mod.urllib.request, "urlopen", _boom)
    with patch("sys.stdin", io.StringIO("{}")):
        rc = mod.main()
    assert rc == 0
    assert called["n"] == 0


def test_push_context_silent_on_supabase_error(monkeypatch, tmp_path):
    """Same policy as pull_context: a session must not break on a Supabase
    hiccup; the failure gets logged to stderr and exit is 0."""
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_USER", "trushi")
    mod = _load("push_context.py")

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"role": "user", "content": "hi"}) + "\n")

    def _boom(*a, **kw):
        raise mod.urllib.error.URLError("supabase down")

    monkeypatch.setattr(mod.urllib.request, "urlopen", _boom)
    with patch("sys.stdin", io.StringIO(json.dumps({
            "transcript_path": str(transcript),
            "last_assistant_message": "hey"}))):
        rc = mod.main()
    assert rc == 0


def test_push_context_dti_user_falls_back_to_username(monkeypatch):
    """Author on the turn_summaries row falls back to the OS-provided
    USERNAME (Windows) or USER (Unix) when DTI_USER is not explicitly
    set."""
    monkeypatch.delenv("DTI_USER", raising=False)
    monkeypatch.setenv("USERNAME", "trush")
    mod = _load("push_context.py")
    assert mod._dti_user() == "trush"


# --- pull_notes.py ----------------------------------------------------------
# The SessionStart companion that pulls the Supabase shared-brain notes and
# prints them for context injection. Same design contract as pull_context.py:
# stdlib only, silent when the mode is not configured, exit 0 on failure.
def test_pull_notes_exits_quiet_when_env_missing(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    mod = _load("pull_notes.py")
    rc = mod.main()
    assert rc == 0
    assert capsys.readouterr().out == ""


def test_pull_notes_prints_digest_oldest_first(monkeypatch, capsys):
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    mod = _load("pull_notes.py")

    # Supabase hands rows back newest first (ts.desc), so pass them in that
    # order and confirm the digest re-sorts to oldest first for readability.
    rows = [
        {"id": 2, "ts": 1700000200.0, "author": "Riley", "tag": "decisions",
         "text": "shipping the parcel preset for the demo"},
        {"id": 1, "ts": 1700000100.0, "author": "Trushi", "tag": "contacts",
         "text": "Jamie at Acme"},
    ]

    class _FakeResp:
        def read(self): return json.dumps(rows).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_urlopen(req, timeout=5):
        # notes.py posts, this one only reads; confirm the auth headers ride
        # along and the query string matches the PostgREST filter we send.
        assert req.headers["Apikey"] == "anon-key"
        assert req.headers["Authorization"] == "Bearer anon-key"
        assert "order=ts.desc" in req.full_url
        assert "limit=100" in req.full_url
        return _FakeResp()

    monkeypatch.setattr(mod.urllib.request, "urlopen", _fake_urlopen)
    rc = mod.main()
    assert rc == 0
    out = capsys.readouterr().out
    assert "Shared team brain" in out
    # oldest first: Trushi's contact note appears before Riley's decision.
    trushi_at = out.index("Jamie at Acme")
    riley_at = out.index("shipping the parcel preset")
    assert trushi_at < riley_at
    # tag and author both surface so the assistant can route the note.
    assert "contacts @ Trushi" in out
    assert "decisions @ Riley" in out


def test_pull_notes_silent_on_supabase_error(monkeypatch, capsys):
    """Session must not break on a Supabase hiccup; log to stderr, exit 0,
    inject nothing this turn."""
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    mod = _load("pull_notes.py")

    def _boom(*a, **kw):
        raise mod.urllib.error.URLError("supabase down")

    monkeypatch.setattr(mod.urllib.request, "urlopen", _boom)
    rc = mod.main()
    assert rc == 0
    assert capsys.readouterr().out == ""


def test_pull_notes_digest_truncates_huge_notes():
    """A giant research-writeup should not swallow the whole context
    window; each note truncates to 800 chars."""
    mod = _load("pull_notes.py")
    huge = "x" * 5000
    out = mod._digest([{"ts": time.time(), "author": "Riley", "tag": "research",
                         "text": huge}])
    lines = [l for l in out.splitlines() if l]
    assert len(lines) == 2  # header + one entry
    assert "..." in lines[1]
    assert len(lines[1]) < 900  # 800 payload + prefix + ellipsis


def test_pull_notes_digest_empty_when_no_notes():
    """No notes yet means no injection at all (not even a header), so a
    fresh session on a brand new Supabase project stays quiet."""
    mod = _load("pull_notes.py")
    assert mod._digest([]) == ""
