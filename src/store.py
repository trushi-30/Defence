"""
store.py - unified event store for both engines.

Every event from perception and delivery lands in one SQLite table, one row
per event, indexed by run_id. This is the single source of truth the diff and
the API read from. Schema columns mirror events.py exactly.
"""

import json
import os
import sqlite3
import tempfile
from typing import List

from events import Event, SCHEMA_VERSION


def _default_store_dir() -> str:
    """
    Resolve a writable, local-disk directory for the event store.

    SQLite needs a filesystem that supports file locking and unlink. Mounted
    or networked folders (the workspace mount, for example) often do not, which
    fails at write or delete time. So the store lives on local disk by default.
    Order of preference: the DTI_STORE_DIR environment variable, then a stable
    folder under the system temp directory. Set DTI_STORE_DIR to pin a location.
    """
    return os.environ.get("DTI_STORE_DIR") or os.path.join(
        tempfile.gettempdir(), "dti_runs"
    )


def store_path(filename: str = "runs.db") -> str:
    """Return an absolute path for a store file inside the local-disk store dir."""
    return os.path.join(_default_store_dir(), filename)


# Default database path, always on local disk so SQLite locking works.
DB_PATH = store_path("runs.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT    NOT NULL,
    engine          TEXT    NOT NULL,
    t               REAL    NOT NULL,
    kind            TEXT    NOT NULL,
    label           TEXT    NOT NULL,
    value           REAL,
    payload         TEXT,
    fidelity        REAL,
    meta            TEXT,
    schema_version  INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_run ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_run_kind ON events(run_id, kind);
"""


def _connect(db_path: str = DB_PATH):
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    return con


def save_events(events: List[Event], db_path: str = DB_PATH) -> int:
    """Persist a list of Events. Returns the number of rows written."""
    con = _connect(db_path)
    with con:
        con.executemany(
            """INSERT INTO events
               (run_id, engine, t, kind, label, value, payload, fidelity, meta,
                schema_version)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            [(e.run_id, e.engine, e.t, e.kind, e.label, e.value,
              json.dumps(e.payload), e.fidelity, json.dumps(e.meta),
              getattr(e, "schema_version", SCHEMA_VERSION))
             for e in events],
        )
    con.close()
    return len(events)


def _row_to_event(r: sqlite3.Row) -> dict:
    keys = r.keys()
    return {
        "run_id": r["run_id"], "engine": r["engine"], "t": r["t"],
        "kind": r["kind"], "label": r["label"], "value": r["value"],
        "payload": json.loads(r["payload"]) if r["payload"] else {},
        "fidelity": r["fidelity"],
        "meta": json.loads(r["meta"]) if r["meta"] else {},
        "schema_version": r["schema_version"] if "schema_version" in keys else None,
    }


def get_run(run_id: str, db_path: str = DB_PATH) -> dict:
    """Return all events for a run plus a metric summary keyed by label."""
    con = _connect(db_path)
    rows = con.execute(
        "SELECT * FROM events WHERE run_id=? ORDER BY t, id", (run_id,)
    ).fetchall()
    con.close()

    events = [_row_to_event(r) for r in rows]
    metrics = {e["label"]: e["value"] for e in events if e["kind"] == "metric"}
    detections = [e for e in events if e["kind"] == "detection"]
    engines = sorted({e["engine"] for e in events})
    fidelity = min([e["fidelity"] for e in events], default=None)

    return {
        "run_id": run_id,
        "engines": engines,
        "n_events": len(events),
        "metrics": metrics,
        "n_detections": len(detections),
        "min_fidelity": fidelity,
        "events": events,
    }


def all_run_ids(db_path: str = DB_PATH) -> List[str]:
    con = _connect(db_path)
    rows = con.execute(
        "SELECT run_id, MIN(id) AS first FROM events GROUP BY run_id ORDER BY first"
    ).fetchall()
    con.close()
    return [r["run_id"] for r in rows]


if __name__ == "__main__":
    # smoke test: write a couple of fake events, read them back
    from events import Event
    smoke_db = store_path("_smoke.db")
    if os.path.exists(smoke_db):
        os.remove(smoke_db)
    save_events([
        Event("t1", "deliver", 0.0, "event", "release", 120.0, fidelity=0.6),
        Event("t1", "deliver", 5.1, "metric", "miss_distance", 6.3, fidelity=0.6),
        Event("t1", "deliver", 5.1, "metric", "cep", 7.8, fidelity=0.6),
    ], db_path=smoke_db)
    print("store dir:", _default_store_dir())
    print("run ids:", all_run_ids(smoke_db))
    print("summary:", {k: v for k, v in get_run("t1", smoke_db).items()
                       if k != "events"})
