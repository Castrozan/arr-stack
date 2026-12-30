import argparse
import subprocess
import time

from cgroup_memory import reclaim_memory
from compose_containers import declared_config_hashes, execute, service_containers

COLD_START_WAIT_SECONDS = 300
STOP_GRACE_SECONDS = 30
HEALTH_PROBE_TIMEOUT_SECONDS = 10
HEALTH_PROBE_INTERVAL_SECONDS = 1


def log(message):
    print(message, flush=True)


def hibernated_current_services(containers, declared_hashes, services):
    return [
        service
        for service in services
        if (owned := [c for c in containers if c.service == service])
        and all(
            container.paused and container.config_hash == declared_hashes.get(service)
            for container in owned
        )
    ]


def answers_health_test(docker, container):
    match container.health_test:
        case ("CMD", *arguments):
            command = arguments
        case ("CMD-SHELL", script):
            command = ["/bin/sh", "-c", script]
        case _:
            return True
    try:
        return (
            subprocess.run(
                [docker, "exec", container.identifier, *command],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=HEALTH_PROBE_TIMEOUT_SECONDS,
            ).returncode
            == 0
        )
    except subprocess.TimeoutExpired:
        return False


def wait_until_answering(docker, project, services):
    deadline = time.monotonic() + COLD_START_WAIT_SECONDS
    pending = set(services)
    while True:
        for container in service_containers(docker, project, sorted(pending)):
            if not container.running:
                raise RuntimeError(f"{container.service} exited while starting")
            if answers_health_test(docker, container):
                pending.discard(container.service)
        if not pending:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"no healthy answer from {' '.join(sorted(pending))}")
        time.sleep(HEALTH_PROBE_INTERVAL_SECONDS)


def wake(compose, docker, project, services):
    containers = service_containers(docker, project, services)
    thawable = hibernated_current_services(
        containers, declared_config_hashes(compose, services), services
    )
    paused_identifiers = [c.identifier for c in containers if c.paused]
    if paused_identifiers:
        execute([docker, "unpause", *paused_identifiers])
    if thawable:
        log(f"thawed {' '.join(thawable)}")
    cold_services = [service for service in services if service not in thawable]
    if cold_services:
        log(f"cold-starting {' '.join(cold_services)}")
        execute(
            [
                compose,
                "up",
                "--detach",
                *cold_services,
            ]
        )
        wait_until_answering(docker, project, services)


def stop(compose, services):
    execute([compose, "stop", "--timeout", str(STOP_GRACE_SECONDS), *services])


def hibernate(compose, docker, project, services):
    awake = [
        container
        for container in service_containers(docker, project, services)
        if container.running and not container.paused
    ]
    if not awake:
        return
    try:
        execute([docker, "pause", *[container.identifier for container in awake]])
    except subprocess.CalledProcessError:
        log("pause failed; stopping instead")
        stop(compose, services)
        return
    for container in awake:
        try:
            reclaim_memory(container.process_id)
        except OSError as error:
            log(f"memory of {container.service} left resident: {error!r}")
    log(f"hibernated {' '.join(sorted({c.service for c in awake}))}")


def settle(compose, docker, project, unit, services):
    if subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0:
        return
    revived = sorted(
        {
            container.service
            for container in service_containers(docker, project, services)
            if container.running
        }
    )
    if not revived:
        return
    log(f"{unit} is inactive; stopping {' '.join(revived)} revived by docker")
    stop(compose, revived)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["wake", "hibernate", "settle"])
    parser.add_argument("--compose", required=True)
    parser.add_argument("--docker", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--unit")
    parser.add_argument("services", nargs="+")
    arguments = parser.parse_args()
    if arguments.action == "wake":
        wake(arguments.compose, arguments.docker, arguments.project, arguments.services)
    elif arguments.action == "hibernate":
        hibernate(
            arguments.compose, arguments.docker, arguments.project, arguments.services
        )
    else:
        settle(
            arguments.compose,
            arguments.docker,
            arguments.project,
            arguments.unit,
            arguments.services,
        )
