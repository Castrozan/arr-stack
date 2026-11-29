import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location(
    "render_compose", ROOT / "nix/modules/stack/render_compose.py"
)
RENDERER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(RENDERER)


def render(**overrides):
    settings = {
        "bindAddress": "192.0.2.10",
        "containerCgroupParent": None,
        "hardwareAcceleration": "cpu",
        "onDemandBackendPorts": {},
        "onDemandComposeServices": [],
        **overrides,
    }
    return RENDERER.render_compose(
        yaml.safe_load((ROOT / "compose.yaml").read_text()), settings
    )


def test_nix_deployment_uses_existing_configuration_without_bootstrapping_credentials():
    document = render()
    services = document["services"]
    assert not {"initialize", "configure", "manage", "cleanup"}.intersection(services)
    for name, service in services.items():
        assert service["container_name"] == f"arr-{name}"
        assert "initialize" not in service.get("depends_on", {})
        assert "profiles" not in service
        assert all(mount.startswith("${ARR_") for mount in service["volumes"])
    assert services["jellyfin"]["volumes"] == [
        "${ARR_CONFIG_ROOT}/jellyfin:/config",
        "${ARR_DATA_ROOT}/media:/media:ro",
    ]
    assert document["networks"]["arrnet"]["ipam"]["config"] == [
        {"subnet": "172.28.0.0/16"}
    ]


def test_nix_supervisor_owns_the_download_chain_lifecycle():
    services = render()["services"]
    for name in ("unarr", "prowlarr", "bazarr", "qbittorrent"):
        assert services[name]["restart"] == "no"
    assert services["jellyfin"]["restart"] == "unless-stopped"
    assert len(services["qbittorrent"]["ports"]) == 1


def test_nix_gpu_and_cgroup_access_are_explicit():
    services = render()["services"]
    assert all("cgroup_parent" not in value for value in services.values())
    assert "devices" not in services["jellyfin"]
    services = render(
        hardwareAcceleration="nvidia", containerCgroupParent="media-containers.slice"
    )["services"]
    assert services["jellyfin"]["devices"] == ["nvidia.com/gpu=all"]
    assert all(
        value["cgroup_parent"] == "media-containers.slice"
        for value in services.values()
    )


def test_loopback_bind_address_does_not_duplicate_published_ports():
    services = render(bindAddress="127.0.0.1")["services"]
    assert (
        len(services["jellyfin"]["ports"]) == len(services["jellyseerr"]["ports"]) == 1
    )


def test_jellyseerr_configuration_and_cache_belong_to_the_configured_nix_owner():
    service = render()["services"]["jellyseerr"]
    assert service["user"] == "${PUID}:${PGID}"
    assert service["tmpfs"] == [
        "/app/.next/cache:uid=${PUID},gid=${PGID},mode=0700,size=67108864"
    ]


def test_provisioning_waits_for_every_application_api():
    from stack.provisioning import APPLICATION_URLS

    services = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]
    dependencies = services["configure"]["depends_on"]
    for application in APPLICATION_URLS:
        service = "unarr" if application in ("sonarr", "radarr") else application
        assert dependencies[service]["condition"] == "service_healthy"


def test_unarr_serves_both_servarr_names_from_one_local_build():
    service = render()["services"]["unarr"]
    assert service["build"]["context"] == "${UNARR_BUILD_CONTEXT}"
    assert service["image"] == "local/unarr:${UNARR_IMAGE_VERSION}"
    assert service["pull_policy"] == "build"
    assert service["networks"]["arrnet"]["aliases"] == [
        "sonarr",
        "radarr",
        "arr-sonarr",
        "arr-radarr",
    ]
    assert service["volumes"] == [
        "${ARR_CONFIG_ROOT}/unarr:/config",
        "${ARR_DATA_ROOT}:/data",
    ]


def test_sonarr_and_radarr_are_not_separate_services():
    assert not {"sonarr", "radarr"}.intersection(render()["services"])


ON_DEMAND_FRONT_END = {
    "onDemandBackendPorts": {"suwayomi": 24567},
    "onDemandComposeServices": ["flaresolverr", "suwayomi"],
}


def test_on_demand_front_end_publishes_only_its_loopback_backend_port():
    service = render(**ON_DEMAND_FRONT_END)["services"]["suwayomi"]
    assert service["ports"] == ["127.0.0.1:24567:4567"]
    assert service["restart"] == "no"


def test_on_demand_compose_services_never_restart_on_their_own():
    services = render(**ON_DEMAND_FRONT_END)["services"]
    assert services["flaresolverr"]["restart"] == "no"
    assert (
        services["flaresolverr"]["ports"]
        == (render()["services"]["flaresolverr"]["ports"])
    )


def test_services_outside_the_on_demand_front_end_render_byte_identically():
    baseline = render()["services"]
    services = render(**ON_DEMAND_FRONT_END)["services"]
    for name in baseline.keys() - {"suwayomi", "flaresolverr"}:
        assert yaml.safe_dump(services[name]) == yaml.safe_dump(baseline[name])


def test_on_demand_front_ends_start_without_serial_health_waits():
    services = render()["services"]
    assert services["suwayomi"]["depends_on"]["flaresolverr"]["condition"] == (
        "service_started"
    )
    for name in (
        "suwayomi",
        "flaresolverr",
        "jellyfin",
        "jellyseerr",
        "audiobookshelf",
        "readmeabook",
    ):
        assert services[name]["healthcheck"]["start_interval"] == "1s"


def test_on_demand_jellyfin_and_jellyseerr_leave_their_loopback_ports_to_the_listener():
    always_on = render()["services"]
    on_demand = render(
        onDemandBackendPorts={"jellyfin": 28096, "jellyseerr": 25055},
        onDemandComposeServices=["jellyfin", "jellyseerr"],
    )["services"]
    assert always_on["jellyfin"]["ports"][-1] == "127.0.0.1:8096:8096"
    assert always_on["jellyseerr"]["ports"][-1] == "127.0.0.1:5055:5055"
    assert on_demand["jellyfin"]["ports"] == ["127.0.0.1:28096:8096"]
    assert on_demand["jellyseerr"]["ports"] == ["127.0.0.1:25055:5055"]
