import json

from http_client import http_request
from runtime_environment import log, parse_iso8601_to_epoch

DEAD_DOWNLOAD_AFTER_SECONDS = 86400


def arr_service_reachable(base_url):
    try:
        status_code, _ = http_request("GET", f"{base_url}/ping", {}, timeout_seconds=8)
        return status_code == 200
    except OSError:
        return False


def queue_record_holds_chain(record, now_epoch):
    if record.get("trackedDownloadState") != "downloading" or record.get("timeleft"):
        return True
    added = record.get("added")
    if not added:
        return True
    return now_epoch - parse_iso8601_to_epoch(added) < DEAD_DOWNLOAD_AFTER_SECONDS


def arr_download_queue_active(arr_endpoints, now_epoch):
    any_endpoint_reachable = False
    dead_download_count = 0
    for base_url, api_key in arr_endpoints:
        try:
            status_code, body = http_request(
                "GET",
                f"{base_url}/api/v3/queue?pageSize=200"
                "&includeUnknownSeriesItems=true&includeUnknownMovieItems=true",
                {"X-Api-Key": api_key},
                timeout_seconds=10,
            )
        except OSError:
            continue
        if status_code != 200:
            continue
        any_endpoint_reachable = True
        records = json.loads(body).get("records", [])
        if any(queue_record_holds_chain(record, now_epoch) for record in records):
            return True
        dead_download_count += len(records)
    if not any_endpoint_reachable:
        return True
    if dead_download_count:
        log(
            f"ignoring {dead_download_count} queued downloads with no transfer for a day"
        )
    return False
