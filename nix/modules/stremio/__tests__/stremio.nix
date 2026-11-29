{
  configuration,
  home,
  lib,
  stremioWebSettings,
}:
let
  inherit (configuration.services.arrStack) bindAddress containerCgroupParent directory;
  webUnit = home.systemd.user.services.stremio-web;
  webEnvironment = lib.concatStringsSep " " webUnit.Service.Environment;
  streamCacheDirectory = "${directory}/data/stremio-cache";
  streamingUnit = configuration.systemd.services.stremio-streaming-server;
  cometUnit = configuration.systemd.services.stremio-comet;
  readinessGateMatches =
    healthUrl: unit:
    unit.serviceConfig.Type == "exec"
    && unit.serviceConfig.Restart == "on-failure"
    && unit.serviceConfig.TimeoutStartSec == "330s"
    && lib.hasSuffix " ${healthUrl}" unit.serviceConfig.ExecStartPost;
  firewall = configuration.networking.firewall;
  gatewaySource = builtins.readFile ../scripts/stremio_gateway/prowlarr_stream_provider.py;
  cometAdapterSource = builtins.readFile ../scripts/stremio_gateway/comet_stream_adapter.py;
  managedProfileSource = lib.concatStrings [
    (builtins.readFile ../scripts/stremio_gateway/managed_profile.js)
    (builtins.readFile ../scripts/stremio_gateway/managed_profile.json)
  ];
  managedServiceWorkerSource = builtins.readFile ../scripts/stremio_gateway/managed_service_worker.js;
  serverSource = builtins.readFile ../scripts/stremio_gateway/__main__.py;
  cometEnvironmentSource = builtins.readFile ../scripts/stremio_comet_environment.py;
in
assert lib.assertMsg (
  lib.hasInfix "STREMIO_BIND_ADDRESS=${bindAddress}" webEnvironment
  && lib.hasInfix "STREMIO_TAILNET_STREAMING_SERVER_URL=http://${bindAddress}:11470/" webEnvironment
  && !(lib.hasInfix "STREMIO_BIND_ADDRESS=0.0.0.0" webEnvironment)
  && !(lib.hasInfix "funnel" (lib.toLower webEnvironment))
) "Stremio Web and its local addon must bind only the private tailnet address";

assert lib.assertMsg (
  lib.hasInfix "github.com/Stremio/stremio-web/releases/download/v5.0.0-beta.39" (
    builtins.readFile ../stremio-home-manager.nix
  )
  && webUnit.Install.WantedBy == [ "default.target" ]
) "Stremio Web must come from a pinned official release and start with the user session";

assert lib.assertMsg
  (
    lib.hasInfix "STREMIO_PUBLIC_WEB_URL=${stremioWebSettings.publicWebUrl}" webEnvironment
    && lib.hasInfix "STREMIO_COMET_URL=http://${bindAddress}:43214" webEnvironment
    && lib.hasInfix "tracker:" cometAdapterSource
    && lib.hasInfix "dht:" cometAdapterSource
    && !(lib.hasInfix "com.lucaszanoni.prowlarr-streams" managedProfileSource)
    && lib.hasInfix "stremio.comet.fast" managedProfileSource
    && lib.hasInfix "STREMIO_TORBOX_API_KEY_FILE=${stremioWebSettings.torboxApiKeyFile}" webEnvironment
    && webUnit.Unit.X-Restart-Triggers == [ stremioWebSettings.torboxApiKeyEncryptedSource ]
    && lib.hasInfix "addonsLocked: true" managedProfileSource
    && lib.hasInfix "https://v3-cinemeta.strem.io/manifest.json" managedProfileSource
    && lib.hasInfix "schema_version" managedProfileSource
    && lib.hasInfix "/managed-profile.js" serverSource
    && lib.hasInfix "/service-worker.js" serverSource
    && lib.hasInfix "caches.delete" managedServiceWorkerSource
    && lib.hasInfix "self.clients.claim()" managedServiceWorkerSource
    && !(lib.hasInfix "/setup" serverSource)
  )
  "ordinary Stremio launches must reconcile the Nix-managed private addons before the upstream application starts";

assert lib.assertMsg
  (
    lib.hasInfix "g0ldyy/comet@sha256:dca62133336e02784d02aaad861381820674d1c8e3e98a03797610b81ee4defe" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--network host" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env PYTHONPYCACHEPREFIX=/app/data/pycache" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--dns 127.0.0.53" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env FASTAPI_HOST=127.0.0.1" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env FASTAPI_PORT=43224" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env PROWLARR_URL=http://${bindAddress}:9696" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--memory 1g" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--cgroup-parent ${containerCgroupParent}" cometUnit.serviceConfig.ExecStart
    && !(lib.hasInfix "--memory-swap" cometUnit.serviceConfig.ExecStart)
    && lib.hasInfix "--cpus 2" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "urllib.request.urlopen('http://127.0.0.1:43224/health', timeout=5)" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--health-start-period 90s" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env INDEXER_MANAGER_TIMEOUT=15" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env GET_TORRENT_TIMEOUT=10" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env 'PROWLARR_INDEXERS=[]'" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env 'INDEXER_LANGUAGES=[\"pt\"]'" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "--env-file /run/stremio-comet/prowlarr.env" cometUnit.serviceConfig.ExecStart
    && lib.hasInfix "${directory}/config/prowlarr/config.xml" (
      lib.concatStringsSep " " cometUnit.serviceConfig.ExecStartPre
    )
    && lib.hasInfix "PROWLARR_API_KEY" cometEnvironmentSource
    && !(lib.hasInfix "PROWLARR_API_KEY=" cometUnit.serviceConfig.ExecStart)
    && !(lib.hasInfix "PUBLIC_BASE_URL=" cometUnit.serviceConfig.ExecStart)
    && cometUnit.wantedBy == [ ]
  )
  "Comet must be digest-pinned, bound to loopback behind its socket activation, resource-bounded and receive the live Prowlarr key outside the Nix store";

assert lib.assertMsg
  (
    lib.hasInfix "STREMIO_PROWLARR_CONFIG_FILE=${stremioWebSettings.prowlarrConfigFile}" webEnvironment
    && lib.hasInfix "read_prowlarr_api_key" serverSource
    && !(lib.hasInfix "runtime-secret" gatewaySource)
  )
  "the Stremio addon must read Prowlarr's API key from live state instead of placing it in the Nix store or browser";

assert lib.assertMsg
  (
    lib.hasInfix "stremio/server:v4.21.1@sha256:3dc145603defba397467b2a2aa2354be2da1f86585d4ab825a70bd72782f2ef4" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--publish " streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--publish 127.0.0.1:21470:11470" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--cgroup-parent ${containerCgroupParent}" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--memory 512m" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--health-cmd \"curl -fsS http://127.0.0.1:11470/\"" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--dns 1.1.1.1" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--dns 8.8.8.8" streamingUnit.serviceConfig.ExecStart
    && !(lib.hasInfix "0.0.0.0" streamingUnit.serviceConfig.ExecStart)
    && streamingUnit.wantedBy == [ ]
    && lib.hasInfix "--init" streamingUnit.serviceConfig.ExecStart
    && streamingUnit.serviceConfig.SuccessExitStatus == 143
  )
  "the official streaming server must be digest-pinned, bound to loopback behind its socket activation, systemd-owned and able to resolve public torrent trackers";

assert lib.assertMsg
  (
    lib.hasInfix "--volume ${streamCacheDirectory}:/root/.stremio-server/stremio-cache" streamingUnit.serviceConfig.ExecStart
    && lib.hasInfix "--volume /var/lib/stremio-streaming-server:/root/.stremio-server" streamingUnit.serviceConfig.ExecStart
    && streamingUnit.unitConfig.RequiresMountsFor == [ streamCacheDirectory ]
  )
  "the stream cache is the only media the streaming server writes and it must land on the configured drive with the unit waiting for that mount, while settings stay in the systemd state directory; a cache back on the root disk is what filled it to 95%";

assert lib.assertMsg
  (
    firewall.interfaces.docker0.allowedTCPPorts == [
      11470
      43212
    ]
    && !(builtins.elem 11470 firewall.allowedTCPPorts)
    && !(builtins.elem 43212 firewall.allowedTCPPorts)
    && !(builtins.elem "docker0" firewall.trustedInterfaces)
  )
  "the streaming container must reach its tailnet-published server and TorBox gateway ports for media probing without opening them on other host interfaces or trusting the entire Docker bridge";
assert lib.assertMsg (
  readinessGateMatches "http://127.0.0.1:43224/health" cometUnit
  && readinessGateMatches "http://127.0.0.1:21470/" streamingUnit
) "Stremio backends must report started only after their loopback health endpoint answers";
true
