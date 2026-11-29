{
  config,
  lib,
  pkgs,
  ...
}:
let
  containerName = "stremio-streaming-server";
  image = "stremio/server:v4.21.1@sha256:3dc145603defba397467b2a2aa2354be2da1f86585d4ab825a70bd72782f2ef4";
  settings = config.services.arrStack;
  stateDirectory = "/var/lib/stremio-streaming-server";
  streamCacheDirectory = "${settings.directory}/data/stremio-cache";
in
{
  config = {
    networking.firewall.interfaces.docker0.allowedTCPPorts = [
      11470
      43212
    ];

    systemd.services.stremio-streaming-server = {
      description = "Private Stremio torrent streaming server";
      after = [
        "docker.service"
        "network-online.target"
        "tailscaled.service"
      ];
      wants = [ "network-online.target" ];
      requires = [ "docker.service" ];
      unitConfig.RequiresMountsFor = [ streamCacheDirectory ];

      serviceConfig = {
        ExecStartPre = [ "-${pkgs.docker}/bin/docker rm --force ${containerName}" ];
        ExecStart = lib.concatStringsSep " " (
          [
            "${pkgs.docker}/bin/docker run"
            "--rm"
            "--init"
            "--name ${containerName}"
            "--memory 512m"
            "--dns 1.1.1.1"
            "--dns 8.8.8.8"
            ''--health-cmd "curl -fsS http://127.0.0.1:11470/"''
            "--health-interval 30s"
            "--health-timeout 5s"
            "--health-start-period 60s"
            "--health-retries 3"
            "--env NO_CORS=1"
            "--env CASTING_DISABLED=1"
            "--publish 127.0.0.1:21470:11470"
            "--volume ${stateDirectory}:/root/.stremio-server"
            "--volume ${streamCacheDirectory}:/root/.stremio-server/stremio-cache"
          ]
          ++ lib.optional (
            settings.containerCgroupParent != null
          ) "--cgroup-parent ${settings.containerCgroupParent}"
          ++ [ image ]
        );
        ExecStartPost = "${pkgs.curl}/bin/curl --fail --silent --retry 120 --retry-all-errors --retry-delay 1 --max-time 3 http://127.0.0.1:21470/";
        ExecStop = "-${pkgs.docker}/bin/docker stop --time 20 ${containerName}";
        Restart = "on-failure";
        RestartSec = "5s";
        StateDirectory = "stremio-streaming-server";
        TimeoutStartSec = "330s";
        TimeoutStopSec = "30s";
        SuccessExitStatus = 143;
        Type = "exec";
      };
    };
  };
}
