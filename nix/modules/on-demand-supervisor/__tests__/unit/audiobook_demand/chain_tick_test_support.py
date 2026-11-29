import supervisor_core
from missing_search import schedule

HOLD_UNIT = "arr-stack-download-chain-front-ends.target"
RECONCILERS = ["arr-config-provisioner.service", "arr-audiobook-provisioner.service"]
CONFIGURATION = {
    "base_command": ["compose"],
    "on_demand_services": ["unarr", "prowlarr"],
    "state_file_path": "/state",
    "jellyseerr_url": "http://jellyseerr",
    "jellyseerr_api_key": "key",
    "radarr_url": "http://radarr",
    "sonarr_url": "http://sonarr",
    "radarr_config_file": "/radarr.xml",
    "sonarr_config_file": "/sonarr.xml",
    "recent_pending_window_seconds": 21600,
    "idle_grace_seconds": 1200,
    "missing_search_state_file": "/missing-sweep-epoch",
    "missing_search_interval_seconds": 21600,
    "missing_search_wake_state_file": "/missing-sweep-wake-epoch",
    "keep_chain_always_on": False,
    "disk_guard": None,
    "readmeabook": {"url": "http://readmeabook"},
    "chain_start_reconciler_units": RECONCILERS,
    "download_chain_hold_unit": HOLD_UNIT,
}


def patch_tick(monkeypatch, running_services, audiobook_demand):
    events = []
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
        supervisor_core, "read_audiobook_demand", lambda *args: audiobook_demand
    )
    monkeypatch.setattr(
        supervisor_core,
        "write_last_active_epoch",
        lambda path, now: events.append(("hold", path)),
    )
    monkeypatch.setattr(schedule, "write_last_active_epoch", lambda path, now: None)
    for module in (supervisor_core, schedule):
        monkeypatch.setattr(
            module,
            "start_on_demand_services",
            lambda base, services, dry_run: events.append(("start", services)),
        )
    monkeypatch.setattr(
        supervisor_core,
        "start_chain_reconcilers",
        lambda units, dry_run: events.append(("reconcile", units)),
    )
    monkeypatch.setattr(
        supervisor_core,
        "hold_download_chain_front_ends",
        lambda unit, running, wait, dry_run: events.append(
            ("front-ends", unit, running, wait)
        ),
    )
    monkeypatch.setattr(
        supervisor_core,
        "trigger_missing_audiobook_search",
        lambda readmeabook, dry_run: events.append(("audiobook-search", None)),
    )
    monkeypatch.setattr(
        supervisor_core,
        "stop_chain_when_idle_past_grace",
        lambda *args: events.append(("idle-check", None)),
    )
    monkeypatch.setattr(
        supervisor_core, "maybe_run_missing_search_sweep", lambda *args: None
    )
    monkeypatch.setattr(supervisor_core, "maybe_alert_blocked_imports", lambda *a: None)
    monkeypatch.setattr(
        supervisor_core, "read_arr_api_key_from_config_xml", lambda path: "key"
    )
    return events
