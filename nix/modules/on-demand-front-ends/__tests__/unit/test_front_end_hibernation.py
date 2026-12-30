import subprocess
import sys
from pathlib import Path

import pytest

HIBERNATION_PACKAGE_DIRECTORY_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "front_end_hibernation"
)
sys.path.insert(0, str(HIBERNATION_PACKAGE_DIRECTORY_PATH))

import cgroup_memory
import hibernation_actions
from compose_containers import ServiceContainer

DECLARED_HASHES = {"jellyfin": "current", "jellyseerr": "current"}


def container(service, running=True, paused=False, config_hash="current"):
    return ServiceContainer(
        identifier=f"{service}-id",
        service=service,
        running=running,
        paused=paused,
        process_id=hash(service) & 0xFFFF,
        config_hash=config_hash,
    )


@pytest.fixture
def commands(monkeypatch):
    executed = []
    monkeypatch.setattr(hibernation_actions, "execute", executed.append)
    monkeypatch.setattr(
        hibernation_actions,
        "declared_config_hashes",
        lambda compose, services: DECLARED_HASHES,
    )
    return executed


def present(monkeypatch, *containers):
    monkeypatch.setattr(
        hibernation_actions,
        "service_containers",
        lambda docker, project, services: [
            each for each in containers if each.service in services
        ],
    )


def test_wake_thaws_current_hibernated_containers_without_a_cold_start(
    monkeypatch, commands
):
    present(monkeypatch, container("jellyfin", paused=True))
    hibernation_actions.wake("compose", "docker", "arr-stack", ["jellyfin"])
    assert commands == [["docker", "unpause", "jellyfin-id"]]


def test_wake_cold_starts_stale_missing_or_stopped_services(monkeypatch, commands):
    awaited = []
    monkeypatch.setattr(
        hibernation_actions,
        "wait_until_answering",
        lambda docker, project, services: awaited.append(services),
    )
    present(
        monkeypatch,
        container("jellyfin", paused=True, config_hash="previous"),
        container("jellyseerr", running=False),
    )
    hibernation_actions.wake(
        "compose", "docker", "arr-stack", ["jellyfin", "jellyseerr", "audiobookshelf"]
    )
    assert commands == [
        ["docker", "unpause", "jellyfin-id"],
        [
            "compose",
            *("up", "--detach"),
            *("jellyfin", "jellyseerr", "audiobookshelf"),
        ],
    ]
    assert awaited == [["jellyfin", "jellyseerr", "audiobookshelf"]]


def test_wait_probes_each_service_until_it_answers(monkeypatch):
    present(monkeypatch, container("jellyfin"), container("jellyseerr"))
    answers = {"jellyfin-id": [True], "jellyseerr-id": [False, True]}
    monkeypatch.setattr(
        hibernation_actions,
        "answers_health_test",
        lambda docker, each: answers[each.identifier].pop(0),
    )
    monkeypatch.setattr(hibernation_actions.time, "sleep", lambda seconds: None)
    hibernation_actions.wait_until_answering(
        "docker", "arr-stack", ["jellyfin", "jellyseerr"]
    )
    assert answers == {"jellyfin-id": [], "jellyseerr-id": []}


def test_wait_fails_at_once_when_a_container_exited(monkeypatch):
    present(monkeypatch, container("jellyfin", running=False))
    with pytest.raises(RuntimeError, match="jellyfin exited"):
        hibernation_actions.wait_until_answering("docker", "arr-stack", ["jellyfin"])


def test_hibernate_pauses_awake_containers_and_reclaims_their_memory(
    monkeypatch, commands
):
    reclaimed = []
    monkeypatch.setattr(hibernation_actions, "reclaim_memory", reclaimed.append)
    jellyfin = container("jellyfin")
    present(monkeypatch, jellyfin, container("jellyseerr", running=False))
    hibernation_actions.hibernate(
        "compose", "docker", "arr-stack", ["jellyfin", "jellyseerr"]
    )
    hibernation_actions.hibernate("compose", "docker", "arr-stack", ["jellyseerr"])
    assert commands == [["docker", "pause", "jellyfin-id"]]
    assert reclaimed == [jellyfin.process_id]


def test_hibernate_stops_the_services_when_docker_cannot_pause(monkeypatch):
    executed = []

    def execute(command):
        executed.append(command)
        if command[1] == "pause":
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(hibernation_actions, "execute", execute)
    present(monkeypatch, container("jellyfin"))
    hibernation_actions.hibernate("compose", "docker", "arr-stack", ["jellyfin"])
    assert executed == [
        ["docker", "pause", "jellyfin-id"],
        ["compose", "stop", "--timeout", "30", "jellyfin"],
    ]


@pytest.mark.parametrize("unit_active", [True, False])
def test_settle_stops_only_revived_containers_of_an_inactive_unit(
    monkeypatch, commands, unit_active
):
    monkeypatch.setattr(
        hibernation_actions.subprocess,
        "run",
        lambda command: subprocess.CompletedProcess(command, 0 if unit_active else 3),
    )
    present(
        monkeypatch,
        container("jellyfin", paused=True),
        container("jellyseerr", running=False),
    )
    hibernation_actions.settle(
        "compose", "docker", "arr-stack", "unit", ["jellyfin", "jellyseerr"]
    )
    expected = (
        [] if unit_active else [["compose", "stop", "--timeout", "30", "jellyfin"]]
    )
    assert commands == expected


def fake_cgroup(tmp_path, monkeypatch):
    (tmp_path / "memory.stat").write_text("anon 300\nfile 200\nshmem 7\n")
    (tmp_path / "memory.current").write_text("900\n")
    monkeypatch.setattr(cgroup_memory, "cgroup_directory", lambda pid: tmp_path)


def test_reclaim_requests_every_anonymous_and_file_byte(tmp_path, monkeypatch):
    fake_cgroup(tmp_path, monkeypatch)
    cgroup_memory.reclaim_memory(1)
    assert (tmp_path / "memory.reclaim").read_text() == "500"


def test_partial_reclaim_is_reported_not_raised(tmp_path, monkeypatch, capsys):
    fake_cgroup(tmp_path, monkeypatch)
    (tmp_path / "memory.reclaim").mkdir()
    cgroup_memory.reclaim_memory(1)
    assert "ended early" in capsys.readouterr().out


def test_cgroup_directory_follows_the_unified_hierarchy(tmp_path, monkeypatch):
    process_cgroup = tmp_path / "cgroup"
    process_cgroup.write_text("0::/media.slice/docker-abc.scope\n")
    real_path = cgroup_memory.Path
    monkeypatch.setattr(
        cgroup_memory,
        "Path",
        lambda value: process_cgroup if value == "/proc/7/cgroup" else real_path(value),
    )
    assert cgroup_memory.cgroup_directory(7) == cgroup_memory.CGROUP_ROOT / (
        "media.slice/docker-abc.scope"
    )
