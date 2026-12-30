import json
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class ServiceContainer:
    identifier: str
    service: str
    running: bool
    paused: bool
    process_id: int
    config_hash: str
    health_test: tuple[str, ...] = ()


def run(command):
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def execute(command):
    subprocess.run(command, check=True)


def service_containers(docker, project, services):
    identifiers = run(
        [
            docker,
            "ps",
            "--all",
            "--quiet",
            "--filter",
            f"label=com.docker.compose.project={project}",
        ]
    ).split()
    if not identifiers:
        return []
    containers = [
        ServiceContainer(
            identifier=entry["Id"],
            service=entry["Config"]["Labels"].get("com.docker.compose.service", ""),
            running=entry["State"]["Running"],
            paused=entry["State"]["Paused"],
            process_id=entry["State"]["Pid"],
            config_hash=entry["Config"]["Labels"].get(
                "com.docker.compose.config-hash", ""
            ),
            health_test=tuple(
                (entry["Config"].get("Healthcheck") or {}).get("Test") or ()
            ),
        )
        for entry in json.loads(run([docker, "inspect", *identifiers]))
    ]
    return [container for container in containers if container.service in services]


def declared_config_hashes(compose, services):
    lines = run([compose, "config", "--hash", ",".join(services)]).splitlines()
    return dict(line.split(maxsplit=1) for line in lines if line.strip())
