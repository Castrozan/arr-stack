import signal
from pathlib import Path

RECLAIM_TIMEOUT_SECONDS = 10
CGROUP_ROOT = Path("/sys/fs/cgroup")


class ReclaimTimedOut(Exception):
    pass


def cgroup_directory(process_id):
    for line in Path(f"/proc/{process_id}/cgroup").read_text().splitlines():
        hierarchy, _, path = line.split(":", 2)
        if hierarchy == "0":
            return CGROUP_ROOT / path.lstrip("/")
    raise FileNotFoundError(f"no unified cgroup for process {process_id}")


def raise_reclaim_timeout(signal_number, frame):
    raise ReclaimTimedOut()


def reclaimable_bytes(directory):
    statistics = dict(
        line.split() for line in (directory / "memory.stat").read_text().splitlines()
    )
    return int(statistics["anon"]) + int(statistics["file"])


def reclaim_memory(process_id):
    directory = cgroup_directory(process_id)
    resident_bytes = int((directory / "memory.current").read_text())
    previous_handler = signal.signal(signal.SIGALRM, raise_reclaim_timeout)
    signal.alarm(RECLAIM_TIMEOUT_SECONDS)
    try:
        (directory / "memory.reclaim").write_text(str(reclaimable_bytes(directory)))
    except (OSError, ReclaimTimedOut) as error:
        print(f"reclaim of {directory.name} ended early: {error!r}", flush=True)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous_handler)
    remaining_bytes = int((directory / "memory.current").read_text())
    print(
        f"{directory.name} resident {resident_bytes >> 20} MiB -> {remaining_bytes >> 20} MiB",
        flush=True,
    )
