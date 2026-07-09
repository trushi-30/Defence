"""
Smoke test the Supabase shared brain end to end: sync_status, post_note,
get_notes. Reads SUPABASE_URL and SUPABASE_KEY from the environment (see
CLAUDE.md's Supabase setup). Prints the raw JSON of every step so a bad
grant, a missing table, or a wrong URL is obvious.

Run:  python scripts/supabase_smoke.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import notes


def main() -> None:
    print("--- sync_status ---")
    print(json.dumps(notes.sync_status(), indent=2))

    print("\n--- post_note ---")
    posted = notes.post_note(
        "Supabase shared brain smoke test",
        tag="decisions",
        author="supabase_smoke.py",
    )
    print(json.dumps(posted, indent=2))

    print("\n--- get_notes(tag='decisions') ---")
    fetched = notes.get_notes(tag="decisions")
    print(json.dumps(fetched, indent=2))


if __name__ == "__main__":
    main()
