"""
events.py - the one shared event schema every engine writes into.

This is the spine of the whole platform. Perception, the airdrop engine, the
flight check, and every orchestrated solver slot all emit the SAME Event shape,
tagged with which `engine` produced it, so they can live under one run_id in the
store and be diffed line by line. Field order matches the store columns exactly.

    kind:     one of "event", "state", "metric", "detection"
    fidelity: 0.0 (not validated / stubbed) .. 1.0 (high trust)
    meta:     free-form, by convention carries not_modeled caveats
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List

# Schema version for the Event record. Bump this whenever the shape of an Event
# changes (a new field, a renamed field, a changed meaning) so that stored runs
# can be read back with the right expectations and diffed safely across versions.
SCHEMA_VERSION = 1


@dataclass
class Event:
    run_id: str
    engine: str
    t: float
    kind: str
    label: str
    value: float = 0.0
    payload: Dict[str, Any] = field(default_factory=dict)
    fidelity: float = 1.0
    meta: Dict[str, Any] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict:
        return asdict(self)


def append_events(path: str, events: List[Event]) -> int:
    """Append events to a JSON-lines file. Returns rows written."""
    import os
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        for e in events:
            f.write(json.dumps(asdict(e)) + "\n")
    return len(events)


def load_events(path: str) -> List[Event]:
    """Read events back from a JSON-lines file."""
    out: List[Event] = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(Event(**json.loads(line)))
    return out
