import argparse
import subprocess

from cgroup_memory import reclaim_memory
from compose_containers import declared_config_hashes, execute, service_containers

COLD_START_WAIT_SECONDS = 300
STOP_GRACE_SECONDS = 30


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
                "--wait",
                "--wait-timeout",
                str(COLD_START_WAIT_SECONDS),
                *cold_services,
            ]
        )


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
