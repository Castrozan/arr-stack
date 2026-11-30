from disk_space_guard import enforce_disk_space_guard
from download_activity import arr_download_queue_active, arr_service_reachable
import download_chain_control
import jellyseerr_client
from import_alerts import maybe_alert_blocked_imports
from import_repair.maintenance import maintain_blocked_imports
from import_repair.repair import maybe_repair_if_unblocked
from missing_search.schedule import (
    maybe_run_missing_search_sweep,
    wake_chain_if_sweep_due,
)
from mount_health_guard import enforce_data_mount_guard
from front_end_state import FrontEndAsleep, front_end_asleep
from readmeabook_client import (
    NO_AUDIOBOOK_DEMAND,
    UNREADABLE_AUDIOBOOK_DEMAND,
    read_audiobook_demand,
    trigger_missing_audiobook_search,
)
from runtime_environment import log, read_arr_api_key_from_config_xml
from download_chain_control import (
    hold_download_chain_front_ends,
    read_last_active_epoch,
    running_on_demand_services,
    start_chain_reconcilers,
    start_on_demand_services,
    stop_on_demand_services,
    write_last_active_epoch,
)
from jellyseerr_client import actionable_requests, retry_request


def held_down_services_from_disk_guard(configuration, base_command, now_epoch, dry_run):
    disk_guard = configuration.get("disk_guard")
    if not disk_guard:
        return []
    return enforce_disk_space_guard(disk_guard, base_command, now_epoch, dry_run)


def read_jellyseerr_demand(configuration, now_epoch, chain_running):
    if front_end_asleep(configuration.get("jellyseerr_unit", "")):
        if chain_running:
            raise FrontEndAsleep("jellyseerr sleeps while the download chain runs")
        log("jellyseerr is asleep; no request can be new")
        return [], []
    return actionable_requests(
        configuration["jellyseerr_url"],
        configuration["jellyseerr_api_key"],
        now_epoch,
        configuration["recent_pending_window_seconds"],
    )


def read_audiobook_demand_for_chain(configuration, now_epoch, chain_running):
    readmeabook = configuration.get("readmeabook")
    if readmeabook and front_end_asleep(readmeabook.get("unit", "")):
        if chain_running:
            log("readmeabook sleeps while the chain runs; its demand is unreadable")
            return UNREADABLE_AUDIOBOOK_DEMAND
        log("readmeabook is asleep; no audiobook demand")
        return NO_AUDIOBOOK_DEMAND
    return read_audiobook_demand(
        readmeabook, now_epoch, configuration["recent_pending_window_seconds"]
    )


def keep_chain_up_for_actionable_requests(
    jellyseerr_url,
    jellyseerr_api_key,
    base_command,
    on_demand_services,
    state_file_path,
    now_epoch,
    radarr_url,
    recent_pending_request_ids,
    failed_request_ids,
    unarr_running,
    dry_run,
):
    if not unarr_running:
        log(
            f"chain needed (pending={len(recent_pending_request_ids)} "
            f"failed={len(failed_request_ids)}); starting chain"
        )
        start_on_demand_services(base_command, on_demand_services, dry_run)
    write_last_active_epoch(state_file_path, now_epoch)
    jellyseerr_client.retry_failed_request_ids(
        (jellyseerr_url, jellyseerr_api_key),
        failed_request_ids,
        lambda: arr_service_reachable(radarr_url),
        dry_run,
        retry_request,
        log,
    )


def reconcile_freshly_started_chain(configuration, audiobook_demand, dry_run):
    hold_download_chain_front_ends(
        configuration.get("download_chain_hold_unit"), True, True, dry_run
    )
    start_chain_reconcilers(
        configuration.get("chain_start_reconciler_units", []), dry_run
    )
    if audiobook_demand.recent_awaiting_search_count:
        trigger_missing_audiobook_search(configuration.get("readmeabook"), dry_run)


def stop_chain_when_idle_past_grace(
    base_command,
    on_demand_services,
    state_file_path,
    now_epoch,
    idle_grace_seconds,
    arr_endpoints,
    dry_run,
):
    if arr_download_queue_active(arr_endpoints, now_epoch):
        write_last_active_epoch(state_file_path, now_epoch)
        log("download queue active; keeping chain up")
        return
    last_active_epoch = read_last_active_epoch(state_file_path)
    if last_active_epoch is None:
        write_last_active_epoch(state_file_path, now_epoch)
        log(
            "no idle baseline recorded yet; recording now and keeping chain up this tick"
        )
        return
    idle_seconds = now_epoch - last_active_epoch
    if idle_seconds >= idle_grace_seconds:
        log(f"idle {int(idle_seconds)}s >= grace {idle_grace_seconds}s; stopping chain")
        stop_on_demand_services(base_command, on_demand_services, dry_run)
    else:
        log(
            f"idle {int(idle_seconds)}s < grace {idle_grace_seconds}s; keeping chain up"
        )


def sync_download_chain_front_end_hold(configuration, dry_run):
    hold_unit = configuration.get("download_chain_hold_unit")
    if not hold_unit:
        return
    chain_running = "unarr" in running_on_demand_services(
        configuration["base_command"], configuration["on_demand_services"]
    )
    hold_download_chain_front_ends(hold_unit, chain_running, False, dry_run)


def run_supervisor_tick(configuration, now_epoch, dry_run):
    base_command = configuration["base_command"]
    if enforce_data_mount_guard(configuration, base_command, now_epoch, dry_run):
        return
    on_demand_services = configuration["on_demand_services"]
    state_file_path = configuration["state_file_path"]
    jellyseerr_url = configuration["jellyseerr_url"]
    jellyseerr_api_key = configuration["jellyseerr_api_key"]
    radarr_url = configuration["radarr_url"]
    sonarr_url = configuration["sonarr_url"]

    held_down_services = held_down_services_from_disk_guard(
        configuration, base_command, now_epoch, dry_run
    )
    effective_services = download_chain_control.services_not_held(
        on_demand_services, held_down_services
    )
    maybe_repair_if_unblocked(
        held_down_services,
        lambda: maintain_blocked_imports(configuration, now_epoch, dry_run),
    )

    if configuration["keep_chain_always_on"]:
        download_chain_control.keep_always_on_services_running(
            base_command,
            on_demand_services,
            effective_services,
            dry_run,
            running_on_demand_services,
            start_on_demand_services,
            log,
        )
        maybe_alert_blocked_imports(configuration, now_epoch, dry_run)
        maybe_run_missing_search_sweep(configuration, now_epoch, dry_run)
        write_last_active_epoch(state_file_path, now_epoch)
        return

    unarr_running = "unarr" in running_on_demand_services(
        base_command, on_demand_services
    )
    recent_pending_request_ids, failed_request_ids = read_jellyseerr_demand(
        configuration, now_epoch, unarr_running
    )
    audiobook_demand = read_audiobook_demand_for_chain(
        configuration, now_epoch, unarr_running
    )
    if audiobook_demand.wants_chain:
        log(
            f"audiobook requests need the chain "
            f"(active={audiobook_demand.active_request_count} "
            f"recent-awaiting-search={audiobook_demand.recent_awaiting_search_count})"
        )
    chain_should_be_up = (
        jellyseerr_client.has_actionable_request_ids(
            recent_pending_request_ids, failed_request_ids
        )
        or audiobook_demand.wants_chain
    )

    if chain_should_be_up:
        keep_chain_up_for_actionable_requests(
            jellyseerr_url,
            jellyseerr_api_key,
            base_command,
            effective_services,
            state_file_path,
            now_epoch,
            radarr_url,
            recent_pending_request_ids,
            failed_request_ids,
            unarr_running,
            dry_run,
        )
        if not unarr_running:
            reconcile_freshly_started_chain(configuration, audiobook_demand, dry_run)
        return

    if not unarr_running:
        if wake_chain_if_sweep_due(
            configuration, effective_services, now_epoch, dry_run
        ):
            reconcile_freshly_started_chain(configuration, audiobook_demand, dry_run)
        return

    maybe_alert_blocked_imports(configuration, now_epoch, dry_run)

    arr_endpoints = [
        (
            radarr_url,
            read_arr_api_key_from_config_xml(configuration["radarr_config_file"]),
        ),
        (
            sonarr_url,
            read_arr_api_key_from_config_xml(configuration["sonarr_config_file"]),
        ),
    ]
    maybe_run_missing_search_sweep(configuration, now_epoch, dry_run)
    if not audiobook_demand.readable:
        log("audiobook demand unreadable; deferring the idle stop")
        return
    stop_chain_when_idle_past_grace(
        base_command,
        on_demand_services,
        state_file_path,
        now_epoch,
        configuration["idle_grace_seconds"],
        arr_endpoints,
        dry_run,
    )
