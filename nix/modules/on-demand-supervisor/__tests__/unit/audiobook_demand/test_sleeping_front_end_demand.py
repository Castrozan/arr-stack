import supervisor_core
from chain_tick_test_support import CONFIGURATION, patch_tick
from missing_search import schedule
from readmeabook_client import ASLEEP_AUDIOBOOK_DEMAND, NO_AUDIOBOOK_DEMAND


def test_readmeabook_refusing_while_the_chain_runs_defers_the_idle_stop(
    monkeypatch,
):
    events = patch_tick(monkeypatch, {"unarr"}, ASLEEP_AUDIOBOOK_DEMAND)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == []


def test_running_chain_with_readable_audiobook_demand_checks_the_idle_stop(
    monkeypatch,
):
    events = patch_tick(monkeypatch, {"unarr"}, NO_AUDIOBOOK_DEMAND)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == [("idle-check", None)]


def test_sleeping_readmeabook_lets_a_stopped_chain_stay_down(monkeypatch):
    events = patch_tick(monkeypatch, set(), ASLEEP_AUDIOBOOK_DEMAND)
    monkeypatch.setattr(schedule, "read_last_active_epoch", lambda path: 1000.0)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1001.0, False)
    assert events == []
