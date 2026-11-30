import supervisor_core
from chain_tick_test_support import CONFIGURATION, patch_tick
from missing_search import schedule
from readmeabook_client import NO_AUDIOBOOK_DEMAND

READMEABOOK_UNIT = "arr-stack-on-demand-readmeabook.service"
SLEEPING_READMEABOOK_CONFIGURATION = {
    **CONFIGURATION,
    "readmeabook": {"url": "http://readmeabook", "unit": READMEABOOK_UNIT},
}


def put_readmeabook_to_sleep(monkeypatch):
    monkeypatch.setattr(
        supervisor_core, "front_end_asleep", lambda unit: unit == READMEABOOK_UNIT
    )
    monkeypatch.setattr(supervisor_core, "read_audiobook_demand", must_not_query)


def must_not_query(*args):
    raise AssertionError("a sleeping readmeabook must not be queried")


def test_readmeabook_sleeping_while_the_chain_runs_defers_the_idle_stop(
    monkeypatch,
):
    events = patch_tick(monkeypatch, {"unarr"}, NO_AUDIOBOOK_DEMAND)
    put_readmeabook_to_sleep(monkeypatch)
    supervisor_core.run_supervisor_tick(
        SLEEPING_READMEABOOK_CONFIGURATION, 1000.0, False
    )
    assert events == []


def test_running_chain_with_readable_audiobook_demand_checks_the_idle_stop(
    monkeypatch,
):
    events = patch_tick(monkeypatch, {"unarr"}, NO_AUDIOBOOK_DEMAND)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == [("idle-check", None)]


def test_sleeping_readmeabook_lets_a_stopped_chain_stay_down(monkeypatch):
    events = patch_tick(monkeypatch, set(), NO_AUDIOBOOK_DEMAND)
    put_readmeabook_to_sleep(monkeypatch)
    monkeypatch.setattr(schedule, "read_last_active_epoch", lambda path: 1000.0)
    supervisor_core.run_supervisor_tick(
        SLEEPING_READMEABOOK_CONFIGURATION, 1001.0, False
    )
    assert events == []
