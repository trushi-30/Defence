"""
test_context.py - the shared-brain context stream.

Local mode is exercised end to end here (round trip, since filter, user
and exclude_user filters, sync_status). The remote mode is exercised in
test_rest_api.py against the /context endpoints, and lightly here for the
"remote configured but unreachable raises" case, which is a promise the
MCP tools rely on to distinguish a real problem from a normal local run.
"""

from __future__ import annotations

import time

import pytest


def test_local_post_get_round_trip(monkeypatch, tmp_path):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    import context
    db = tmp_path / "context.db"
    posted = context.local_post_context("alice", context.KIND_TURN_SUMMARY,
                                         "did a thing", session_id="s-1",
                                         db_path=str(db))
    assert posted["ok"] is True
    assert posted["id"] >= 1

    fetched = context.local_get_context(db_path=str(db))
    assert len(fetched) == 1
    assert fetched[0]["user"] == "alice"
    assert fetched[0]["kind"] == context.KIND_TURN_SUMMARY
    assert fetched[0]["text"] == "did a thing"
    assert fetched[0]["session_id"] == "s-1"


def test_local_since_filter_returns_only_newer_entries(tmp_path):
    import context
    db = str(tmp_path / "context.db")
    context.local_post_context("a", "turn_summary", "old", db_path=db)
    cutoff = time.time()
    time.sleep(0.01)
    context.local_post_context("a", "turn_summary", "new", db_path=db)
    fetched = context.local_get_context(since=cutoff, db_path=db)
    assert [e["text"] for e in fetched] == ["new"]


def test_local_user_and_exclude_user_filters(tmp_path):
    import context
    db = str(tmp_path / "context.db")
    context.local_post_context("alice", "turn_summary", "A1", db_path=db)
    context.local_post_context("bob", "turn_summary", "B1", db_path=db)
    context.local_post_context("alice", "decision", "A2", db_path=db)
    only_alice = context.local_get_context(user="alice", db_path=db)
    assert {e["text"] for e in only_alice} == {"A1", "A2"}
    everyone_but_alice = context.local_get_context(exclude_user="alice", db_path=db)
    assert {e["text"] for e in everyone_but_alice} == {"B1"}


def test_dispatched_post_and_get_use_local_when_unconfigured(monkeypatch, tmp_path):
    """post_context / get_context (not the local_ variants) pick local mode
    when DTI_BRAIN_URL is unset, and stamp the returned dict with mode=local."""
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    import context
    monkeypatch.setattr(context, "CONTEXT_DB_PATH", str(tmp_path / "d.db"))
    out = context.post_context("alice", "turn_summary", "hi")
    assert out["mode"] == "local"
    got = context.get_context()
    assert got["mode"] == "local"
    assert [e["text"] for e in got["entries"]] == ["hi"]


def test_sync_status_local_when_unconfigured(monkeypatch):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    import context
    out = context.sync_status()
    assert out["mode"] == "local"
    assert out["reachable"] is True
    assert out["url"] is None


def test_post_context_raises_when_remote_configured_but_unreachable(monkeypatch):
    # port 1 is reserved; nothing will answer. This is the promise the MCP
    # tools rely on: a real remote failure surfaces to the caller (the hook
    # scripts absorb it themselves; direct callers see it).
    monkeypatch.setenv("DTI_BRAIN_URL", "http://127.0.0.1:1")
    import context
    with pytest.raises(RuntimeError):
        context.post_context("alice", "turn_summary", "should not silently succeed")
