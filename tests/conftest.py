"""
Test-wide fixtures.

The shared-brain env vars are cleared at the start of every test so a
developer running pytest on a machine that has SUPABASE_URL, SLACK_BOT_TOKEN,
or DTI_BRAIN_URL set in their shell does not accidentally flip a test that
expected local-only mode into a shared mode (or vice versa). Individual tests
opt into a specific mode by setting the env vars they need on top of a known
empty baseline.
"""

import pytest


_SHARED_BRAIN_ENV_VARS = (
    "SUPABASE_URL",
    "SUPABASE_KEY",
    "SLACK_BOT_TOKEN",
    "SLACK_CHANNEL_ID",
    "SLACK_RESEARCH_CHANNEL_ID",
    "DTI_BRAIN_URL",
    "DTI_USER",
)


@pytest.fixture(autouse=True)
def _clear_shared_brain_env(monkeypatch):
    for var in _SHARED_BRAIN_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
