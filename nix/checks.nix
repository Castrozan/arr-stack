{
  pkgs,
  stackModule,
  stremioSystemModule,
  stremioHomeModule,
  nixosSystem,
}:
let
  stremioWebSettings = {
    bindAddress = "192.0.2.10";
    publicWebUrl = "https://stream.example.test";
    prowlarrConfigFile = "/home/media/arr-stack/config/prowlarr/config.xml";
    torboxApiKeyFile = "/run/secrets/torbox-api-key";
    torboxApiKeyEncryptedSource = "/encrypted/torbox-api-key.age";
  };
  system = nixosSystem {
    system = pkgs.stdenv.hostPlatform.system;
    modules = [
      stackModule
      stremioSystemModule
      {
        system.stateVersion = "25.11";
        users.users.media = {
          isNormalUser = true;
          home = "/home/media";
          group = "users";
          uid = 2000;
        };
        home-manager.useGlobalPkgs = true;
        hardware.nvidia-container-toolkit.enable = true;
        home-manager.users.media = {
          imports = [ stremioHomeModule ];
          home.stateVersion = "25.11";
          services.stremioWeb = stremioWebSettings;
        };
        services.arrStack = {
          enable = true;
          user = "media";
          bindAddress = stremioWebSettings.bindAddress;
          containerCgroupParent = "test-containers.slice";
          onDemandFrontEnds.suwayomi = {
            composeServices = [
              "flaresolverr"
              "suwayomi"
            ];
            backendPort = 24567;
          };
          secrets = builtins.listToAttrs (
            map
              (name: {
                inherit name;
                value.file = "/run/secrets/${name}";
              })
              [
                "jellyfinApiKey"
                "qbittorrentPassword"
                "bazarrPassword"
                "radarrPassword"
                "sonarrPassword"
                "prowlarrPassword"
              ]
          );
        };
      }
    ];
  };
  configuration = system.config;
  yamlPython = pkgs.python3.withPackages (packages: [ packages.pyyaml ]);
  home = configuration.home-manager.users.media;
  compose = home.home.file."arr-stack/docker-compose.yml".source;
  environment = pkgs.writeText "arr-check.env" home.home.file."arr-stack/.env".text;
  desiredState =
    configuration.systemd.services.arr-config-provisioner.environment.ARR_PROVISIONER_DESIRED_STATE_DIR;
  services = configuration.systemd.services;
  alwaysOnApply = services.arr-stack-front-ends-compose.serviceConfig.ExecStart;
  onDemandServices = configuration.custom.arrStackOnDemandSupervisor.onDemandServices;
  idleChainServices =
    (system.extendModules {
      modules = [
        {
          services.arrStack = {
            keepChainAlwaysOn = false;
            secrets = {
              audiobookshelfPassword.file = "/run/secrets/audiobookshelfPassword";
              readmeabookPassword.file = "/run/secrets/readmeabookPassword";
            };
          };
        }
      ];
    }).config.systemd.services;
  sleepingFrontEnds =
    (system.extendModules {
      modules = [
        {
          services.arrStack = {
            keepChainAlwaysOn = false;
            secrets = {
              audiobookshelfPassword.file = "/run/secrets/audiobookshelfPassword";
              readmeabookPassword.file = "/run/secrets/readmeabookPassword";
            };
            onDemandFrontEnds = {
              jellyfin = {
                composeServices = [ "jellyfin" ];
                backendPort = 28096;
              };
              jellyseerr = {
                composeServices = [ "jellyseerr" ];
                backendPort = 25055;
              };
              audiobookshelf = {
                composeServices = [ "audiobookshelf" ];
                backendPort = 23378;
              };
              readmeabook = {
                composeServices = [ "readmeabook" ];
                backendPort = 23030;
              };
            };
          };
          custom.arrMediaLoginRateLimitProxy = {
            enable = true;
            origins = [
              {
                listenPort = 9401;
                upstreamUrl = "http://192.0.2.10:8096";
                coldStart = {
                  displayName = "Jellyfin";
                  readinessPath = "/health";
                };
              }
            ];
          };
        }
      ];
    }).config;
  sleepingServices = sleepingFrontEnds.systemd.services;
  sleepingSupervisorEnvironment = sleepingServices.arr-stack-on-demand-supervisor.environment;
  coldStartOrigin =
    sleepingFrontEnds.services.nginx.virtualHosts.arr-media-ratelimit-origin-9401.locations;
  stremioContract = import ./modules/stremio/__tests__/stremio.nix {
    inherit (pkgs) lib;
    inherit configuration home stremioWebSettings;
  };
  idleSupervisorEnvironment = idleChainServices.arr-stack-on-demand-supervisor.environment;
in
{
  deployment =
    assert stremioContract;
    assert configuration.systemd.services.arr-download-cleanup.serviceConfig.User == "media";
    assert configuration.custom.arrStackOnDemandSupervisor.keepChainAlwaysOn;
    assert configuration.hardware.nvidia-container-toolkit.enable;
    assert configuration.services.arrStack.hardwareAcceleration == "cpu";
    assert configuration.services.arrStack.userId == 2000;
    assert pkgs.lib.hasInfix "chown -R 2000:100"
      configuration.systemd.services.arr-stack-front-ends-compose.preStart;
    assert !(configuration.systemd.services ? jellyseerr-email-notifications);
    assert !(configuration.systemd.services ? suwayomi-extension-repositories);
    assert configuration.systemd.services.arr-stack-front-ends-compose.serviceConfig.ExecStart != "";
    assert !(configuration.systemd.services ? arr-stack-drive-guard);
    assert
      configuration.systemd.services.jellyfin-library-access-provisioner.environment.ARR_USERS_LIBRARY_ROOT
      == "/media";
    assert builtins.elem "arr-stack-front-ends-compose.service"
      services.jellyseerr-account-permission-provisioner.after;
    assert builtins.elem "arr-stack-front-ends-compose.service" services.arr-download-cleanup.after;
    assert services ? arr-stack-on-demand-suwayomi;
    assert services.arr-stack-on-demand-suwayomi.unitConfig.StopWhenUnneeded;
    assert !(services.arr-config-provisioner.serviceConfig ? ExecCondition);
    assert services.arr-stack-on-demand-supervisor.environment.ARR_CHAIN_START_RECONCILER_UNITS == "";
    assert idleChainServices.arr-config-provisioner.serviceConfig ? ExecCondition;
    assert idleChainServices.arr-audiobook-provisioner.serviceConfig ? ExecCondition;
    assert
      idleSupervisorEnvironment.ARR_CHAIN_START_RECONCILER_UNITS
      == "arr-config-provisioner.service arr-audiobook-provisioner.service";
    assert idleSupervisorEnvironment.READMEABOOK_URL == "http://192.0.2.10:3030";
    assert idleSupervisorEnvironment.READMEABOOK_PASSWORD_FILE == "/run/secrets/readmeabookPassword";
    assert services.arr-stack-on-demand-supervisor.environment.READMEABOOK_PASSWORD_FILE == "";
    assert
      !(builtins.elem "arr-stack-front-ends-compose.service" idleChainServices.arr-download-cleanup.after);
    assert !(sleepingServices ? arr-stack-front-ends-compose);
    assert pkgs.lib.hasInfix "config/jellyseerr"
      sleepingServices.arr-stack-on-demand-jellyseerr.preStart;
    assert builtins.elem "arr-stack-on-demand-jellyfin.service"
      sleepingServices.arr-stack-on-demand-jellyseerr.requires;
    assert builtins.elem "arr-stack-on-demand-audiobookshelf.service"
      sleepingServices.arr-stack-on-demand-readmeabook.requires;
    assert
      sleepingFrontEnds.systemd.targets.arr-stack-download-chain-front-ends.wants == [
        "arr-stack-on-demand-audiobookshelf.service"
        "arr-stack-on-demand-jellyfin.service"
        "arr-stack-on-demand-jellyseerr.service"
        "arr-stack-on-demand-readmeabook.service"
      ];
    assert
      sleepingSupervisorEnvironment.ARR_DOWNLOAD_CHAIN_HOLD_UNIT
      == "arr-stack-download-chain-front-ends.target";
    assert services.arr-stack-on-demand-supervisor.environment.ARR_DOWNLOAD_CHAIN_HOLD_UNIT == "";
    assert sleepingSupervisorEnvironment.JELLYSEERR_URL == "http://127.0.0.1:25055";
    assert sleepingSupervisorEnvironment.READMEABOOK_URL == "http://127.0.0.1:23030";
    assert sleepingSupervisorEnvironment.JELLYSEERR_UNIT == "arr-stack-on-demand-jellyseerr.service";
    assert sleepingSupervisorEnvironment.READMEABOOK_UNIT == "arr-stack-on-demand-readmeabook.service";
    assert services.arr-stack-on-demand-supervisor.environment.JELLYSEERR_UNIT == "";
    assert pkgs.lib.hasInfix "front_end_hibernation wake --compose"
      sleepingServices.arr-stack-on-demand-jellyfin.serviceConfig.ExecStart;
    assert pkgs.lib.hasInfix "front_end_hibernation hibernate --compose"
      sleepingServices.arr-stack-on-demand-jellyfin.serviceConfig.ExecStop;
    assert
      !(builtins.elem "arr-stack-on-demand-jellyfin.service" sleepingServices.arr-stack-on-demand-jellyseerr.after);
    assert builtins.elem "docker.service"
      sleepingServices.arr-stack-on-demand-front-ends-settle.wantedBy;
    assert builtins.any (pkgs.lib.hasInfix "settle --compose") (
      sleepingServices.arr-stack-on-demand-front-ends-settle.serviceConfig.ExecStart
    );
    assert pkgs.lib.hasSuffix "is-active --quiet arr-stack-on-demand-jellyfin.service"
      sleepingServices.jellyfin-subtitle-extraction-warmer.serviceConfig.ExecCondition;
    assert !(services.jellyfin-subtitle-extraction-warmer.serviceConfig ? ExecCondition);
    assert pkgs.lib.hasInfix "auth_request /__arr-on-demand-ready;" coldStartOrigin."/".extraConfig;
    assert coldStartOrigin."= /__arr-on-demand-ready".proxyPass == "http://192.0.2.10:8096/health";
    pkgs.runCommand "arr-stack-deployment-check" { nativeBuildInputs = [ pkgs.docker-compose ]; } ''
      docker-compose --file ${compose} --env-file ${environment} config --quiet
      test -f ${desiredState}/prowlarr/indexer.json
      test -f ${desiredState}/sonarr/notification.json
      test -f ${desiredState}/radarr/notification.json
      ${pkgs.lib.concatMapStringsSep "\n" (
        service: "grep -qx -- '    container_name: arr-${service}' ${compose}"
      ) onDemandServices}
      grep -q -- "up --detach --wait --wait-timeout" ${alwaysOnApply}
      grep -q -- " qbittorrent" ${alwaysOnApply}
      ! grep -q -- " suwayomi" ${alwaysOnApply}
      ! grep -q -- " flaresolverr" ${alwaysOnApply}
      ${yamlPython}/bin/python3 -c '
      import sys
      import yaml
      services = yaml.safe_load(open(sys.argv[1]))["services"]
      assert services["suwayomi"]["ports"] == ["127.0.0.1:24567:4567"], services["suwayomi"]["ports"]
      assert services["suwayomi"]["restart"] == "no"
      assert services["flaresolverr"]["restart"] == "no"
      ' ${compose}
      cp ${compose} "$out"
    '';
}
