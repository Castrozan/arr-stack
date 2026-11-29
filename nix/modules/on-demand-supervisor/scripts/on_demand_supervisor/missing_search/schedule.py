from download_chain_control import (
    read_last_active_epoch,
    start_on_demand_services,
    write_last_active_epoch,
)
from missing_search.sweep import run_missing_search_sweep
from readmeabook_client import trigger_missing_audiobook_search
from runtime_environment import log, read_arr_api_key_from_config_xml


def interval_elapsed_since_stamp(state_file_path, now_epoch, interval_seconds):
    stamped_epoch = read_last_active_epoch(state_file_path)
    return stamped_epoch is None or now_epoch - stamped_epoch >= interval_seconds


def missing_search_sweep_due(configuration, now_epoch):
    return interval_elapsed_since_stamp(
        configuration["missing_search_state_file"],
        now_epoch,
        configuration["missing_search_interval_seconds"],
    )


def sweep_wake_due(configuration, now_epoch):
    return missing_search_sweep_due(
        configuration, now_epoch
    ) and interval_elapsed_since_stamp(
        configuration["missing_search_wake_state_file"],
        now_epoch,
        configuration["missing_search_interval_seconds"],
    )


def maybe_run_missing_search_sweep(configuration, now_epoch, dry_run):
    if not missing_search_sweep_due(configuration, now_epoch):
        return
    radarr_endpoint = (
        configuration["radarr_url"],
        read_arr_api_key_from_config_xml(configuration["radarr_config_file"]),
    )
    sonarr_endpoint = (
        configuration["sonarr_url"],
        read_arr_api_key_from_config_xml(configuration["sonarr_config_file"]),
    )
    swept = run_missing_search_sweep(
        radarr_endpoint, sonarr_endpoint, now_epoch, dry_run
    )
    if swept:
        trigger_missing_audiobook_search(configuration.get("readmeabook"), dry_run)
        write_last_active_epoch(configuration["missing_search_state_file"], now_epoch)
        write_last_active_epoch(configuration["state_file_path"], now_epoch)


def wake_chain_if_sweep_due(configuration, on_demand_services, now_epoch, dry_run):
    if not sweep_wake_due(configuration, now_epoch):
        log("no actionable requests and chain is down; nothing to do")
        return False
    log("missing search due and chain is down; waking chain for the scheduled sweep")
    start_on_demand_services(configuration["base_command"], on_demand_services, dry_run)
    write_last_active_epoch(configuration["state_file_path"], now_epoch)
    write_last_active_epoch(configuration["missing_search_wake_state_file"], now_epoch)
    return True
