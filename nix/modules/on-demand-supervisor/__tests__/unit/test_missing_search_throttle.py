import sys
from pathlib import Path

SUPERVISOR_PACKAGE_DIRECTORY_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "on_demand_supervisor"
)
sys.path.insert(0, str(SUPERVISOR_PACKAGE_DIRECTORY_PATH))

import supervisor_core
from missing_search import schedule

CONFIGURATION = {
    "radarr_url": "http://radarr",
    "sonarr_url": "http://sonarr",
    "radarr_config_file": "/radarr.xml",
    "sonarr_config_file": "/sonarr.xml",
    "missing_search_state_file": "/missing-sweep-epoch",
    "missing_search_interval_seconds": 21600,
    "missing_search_wake_state_file": "/missing-sweep-wake-epoch",
    "state_file_path": "/state",
}
TICK_CONFIGURATION = {
    **CONFIGURATION,
    "base_command": ["compose"],
    "on_demand_services": ["unarr"],
    "jellyseerr_url": "http://jellyseerr",
    "jellyseerr_api_key": "key",
    "recent_pending_window_seconds": 21600,
    "idle_grace_seconds": 1200,
    "keep_chain_always_on": False,
    "disk_guard": None,
}


def patch_common(monkeypatch, last_sweep_epoch, sweep_return):
    sweep_calls = []
    stamped_epochs = []
    monkeypatch.setattr(
        schedule, "read_arr_api_key_from_config_xml", lambda path: "key"
    )
    monkeypatch.setattr(
        schedule, "read_last_active_epoch", lambda path: last_sweep_epoch
    )
    monkeypatch.setattr(
        schedule,
        "write_last_active_epoch",
        lambda path, now: stamped_epochs.append(now),
    )
    monkeypatch.setattr(
        schedule,
        "run_missing_search_sweep",
        lambda *args, **kwargs: sweep_calls.append(True) or sweep_return,
    )
    return sweep_calls, stamped_epochs


def patch_idle_tick(monkeypatch, running_services):
    monkeypatch.setattr(
        supervisor_core, "enforce_data_mount_guard", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(
        supervisor_core, "actionable_requests", lambda *args, **kwargs: ([], [])
    )
    monkeypatch.setattr(
        supervisor_core,
        "running_on_demand_services",
        lambda base, services: running_services,
    )
    monkeypatch.setattr(
        supervisor_core, "read_arr_api_key_from_config_xml", lambda path: "key"
    )


def test_sweep_is_skipped_within_the_throttle_interval(monkeypatch):
    sweep_calls, stamped_epochs = patch_common(monkeypatch, 1000.0, True)
    schedule.maybe_run_missing_search_sweep(CONFIGURATION, 1100.0, False)
    assert sweep_calls == []
    assert stamped_epochs == []


def test_sweep_runs_and_stamps_when_interval_elapsed_and_indexers_active(monkeypatch):
    sweep_calls, stamped_epochs = patch_common(monkeypatch, 1000.0, True)
    schedule.maybe_run_missing_search_sweep(CONFIGURATION, 1000.0 + 30000, False)
    assert sweep_calls == [True]
    assert stamped_epochs == [1000.0 + 30000, 1000.0 + 30000]


def test_sweep_runs_without_stamping_when_all_indexers_deferred(monkeypatch):
    sweep_calls, stamped_epochs = patch_common(monkeypatch, None, False)
    schedule.maybe_run_missing_search_sweep(CONFIGURATION, 5000.0, False)
    assert sweep_calls == [True]
    assert stamped_epochs == []


def test_on_demand_idle_tick_sweeps_before_the_idle_stop_decision(monkeypatch):
    call_order = []
    patch_idle_tick(monkeypatch, {"unarr"})
    monkeypatch.setattr(
        supervisor_core,
        "maybe_run_missing_search_sweep",
        lambda configuration, now, dry_run: call_order.append(("sweep", now)),
    )
    monkeypatch.setattr(
        supervisor_core,
        "stop_chain_when_idle_past_grace",
        lambda *args, **kwargs: call_order.append(("stop", None)),
    )
    supervisor_core.run_supervisor_tick(TICK_CONFIGURATION, 1000.0, False)
    assert call_order == [("sweep", 1000.0), ("stop", None)]


def test_stopped_chain_wakes_for_a_due_sweep_and_holds_through_the_grace(monkeypatch):
    started_services = []
    stamped_files = []
    patch_idle_tick(monkeypatch, set())
    monkeypatch.setattr(schedule, "read_last_active_epoch", lambda path: 1000.0)
    monkeypatch.setattr(
        schedule,
        "start_on_demand_services",
        lambda base, services, dry_run: started_services.append((base, services)),
    )
    monkeypatch.setattr(
        schedule,
        "write_last_active_epoch",
        lambda path, now: stamped_files.append((path, now)),
    )
    supervisor_core.run_supervisor_tick(TICK_CONFIGURATION, 1000.0 + 21600, False)
    assert started_services == [(["compose"], ["unarr"])]
    assert stamped_files == [
        ("/state", 1000.0 + 21600),
        ("/missing-sweep-wake-epoch", 1000.0 + 21600),
    ]


def test_stopped_chain_stays_down_until_the_sweep_is_due(monkeypatch):
    started_services = []
    monkeypatch.setattr(schedule, "read_last_active_epoch", lambda path: 1000.0)
    monkeypatch.setattr(
        schedule,
        "start_on_demand_services",
        lambda base, services, dry_run: started_services.append(services),
    )
    schedule.wake_chain_if_sweep_due(
        TICK_CONFIGURATION, ["unarr"], 1000.0 + 21599, False
    )
    assert started_services == []


def test_unproductive_sweep_wake_waits_a_full_interval_before_waking_again(
    monkeypatch,
):
    started_services = []
    stamps = {"/missing-sweep-epoch": None, "/missing-sweep-wake-epoch": 1000.0}
    monkeypatch.setattr(schedule, "read_last_active_epoch", stamps.get)
    monkeypatch.setattr(
        schedule,
        "start_on_demand_services",
        lambda base, services, dry_run: started_services.append(services),
    )
    monkeypatch.setattr(schedule, "write_last_active_epoch", lambda path, now: None)
    assert not schedule.wake_chain_if_sweep_due(
        TICK_CONFIGURATION, ["unarr"], 1000.0 + 21599, False
    )
    assert schedule.wake_chain_if_sweep_due(
        TICK_CONFIGURATION, ["unarr"], 1000.0 + 21600, False
    )
    assert started_services == [["unarr"]]


def test_completed_sweep_rearms_the_idle_grace(monkeypatch):
    stamped_files = []
    patch_common(monkeypatch, None, True)
    monkeypatch.setattr(
        schedule,
        "write_last_active_epoch",
        lambda path, now: stamped_files.append(path),
    )
    schedule.maybe_run_missing_search_sweep(CONFIGURATION, 5000.0, False)
    assert stamped_files == ["/missing-sweep-epoch", "/state"]
