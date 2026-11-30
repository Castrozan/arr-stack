{
  config,
  lib,
  pkgs,
  ...
}:
let
  arrStackOnDemandSupervisorConfig = config.custom.arrStackOnDemandSupervisor;
  diskGuardConfig = arrStackOnDemandSupervisorConfig.diskGuard;
  mountGuardConfig = arrStackOnDemandSupervisorConfig.mountGuard;
  readMeABookConfig = arrStackOnDemandSupervisorConfig.readMeABook;
  supervisorPackageDirectory = ./scripts/on_demand_supervisor;
  stateDirectoryName = "arr-stack-on-demand-supervisor";
  stackHome = arrStackOnDemandSupervisorConfig.stackHomeDirectory;
  diskGuardPath = if diskGuardConfig.path == "" then stackHome else diskGuardConfig.path;
  driveGuardStopScript = pkgs.writeShellScript "arr-stack-drive-guard-stop" ''
    ${pkgs.docker-compose}/bin/docker-compose \
      --file ${stackHome}/docker-compose.yml \
      --env-file ${stackHome}/.env \
      --project-directory ${stackHome} \
      --project-name ${arrStackOnDemandSupervisorConfig.composeProjectName} \
      stop --timeout 30 ${lib.concatStringsSep " " arrStackOnDemandSupervisorConfig.onDemandServices} || true
  '';
  alwaysOnServices =
    mountGuardConfig.frontEndServices
    ++ lib.optionals arrStackOnDemandSupervisorConfig.keepChainAlwaysOn arrStackOnDemandSupervisorConfig.onDemandServices;
  alwaysOnHealthyTimeoutSeconds = 300;
  frontEndComposeCommand = ''
    ${pkgs.docker-compose}/bin/docker-compose \
      --file ${stackHome}/docker-compose.yml \
      --env-file ${stackHome}/.env \
      --project-directory ${stackHome} \
      --project-name ${arrStackOnDemandSupervisorConfig.composeProjectName} \
      up --detach --wait --wait-timeout ${toString alwaysOnHealthyTimeoutSeconds} \
      ${lib.concatStringsSep " " alwaysOnServices}
  '';
  frontEndApplyScript = pkgs.writeShellScript "arr-stack-front-ends-apply" frontEndComposeCommand;
  driveGuardStartScript = pkgs.writeShellScript "arr-stack-drive-guard-start" ''
    ${frontEndApplyScript} || true
  '';
  frontEndApplyCommand =
    if alwaysOnServices == [ ] then "${pkgs.coreutils}/bin/true" else frontEndApplyScript;
  driveGuardStartCommand =
    if alwaysOnServices == [ ] then "${pkgs.coreutils}/bin/true" else driveGuardStartScript;
  frontEndComposeGuardUnits = lib.optional (
    mountGuardConfig.dataDeviceUnit != ""
  ) "arr-stack-drive-guard.service";
in
{
  imports = [ ./arr-stack-on-demand-supervisor-options-nixos.nix ];

  config = lib.mkIf arrStackOnDemandSupervisorConfig.enable {
    systemd = {
      services = {
        arr-stack-on-demand-supervisor = {
          description = "Bring the arr-stack download chain up on demand and stop it when idle";
          after = [
            "docker.service"
            "network-online.target"
          ];
          wants = [ "network-online.target" ];
          path = [ pkgs.docker ];
          environment = {
            ARR_COMPOSE_FILE = "${stackHome}/docker-compose.yml";
            ARR_ENV_FILE = "${stackHome}/.env";
            ARR_PROJECT_DIRECTORY = stackHome;
            ARR_COMPOSE_PROJECT = arrStackOnDemandSupervisorConfig.composeProjectName;
            DOCKER_COMPOSE_BIN = "${pkgs.docker-compose}/bin/docker-compose";
            ARR_ON_DEMAND_SERVICES = lib.concatStringsSep " " arrStackOnDemandSupervisorConfig.onDemandServices;
            ARR_IDLE_GRACE_SECONDS = toString arrStackOnDemandSupervisorConfig.idleGraceSeconds;
            ARR_KEEP_CHAIN_ALWAYS_ON =
              if arrStackOnDemandSupervisorConfig.keepChainAlwaysOn then "true" else "false";
            ARR_RECENT_PENDING_WINDOW_SECONDS = toString arrStackOnDemandSupervisorConfig.recentPendingWindowSeconds;
            ARR_STATE_FILE = "/var/lib/${stateDirectoryName}/last-active-epoch";
            ARR_MISSING_SEARCH_STATE_FILE = "/var/lib/${stateDirectoryName}/missing-search-epoch";
            ARR_MISSING_SEARCH_WAKE_STATE_FILE = "/var/lib/${stateDirectoryName}/missing-search-wake-epoch";
            ARR_MISSING_SEARCH_INTERVAL_SECONDS = toString arrStackOnDemandSupervisorConfig.missingItemSearchIntervalSeconds;
            ARR_BIND_ADDRESS_KEY = arrStackOnDemandSupervisorConfig.bindAddressKey;
            JELLYSEERR_URL = arrStackOnDemandSupervisorConfig.jellyseerrUrl;
            JELLYSEERR_UNIT = arrStackOnDemandSupervisorConfig.jellyseerrUnit;
            JELLYSEERR_SETTINGS_FILE = "${stackHome}/config/jellyseerr/settings.json";
            RADARR_PORT = arrStackOnDemandSupervisorConfig.radarrPort;
            RADARR_CONFIG_FILE = "${stackHome}/config/unarr/radarr/config.xml";
            SONARR_PORT = arrStackOnDemandSupervisorConfig.sonarrPort;
            SONARR_CONFIG_FILE = "${stackHome}/config/unarr/sonarr/config.xml";
            ARR_DISK_GUARD_PATH = diskGuardPath;
            ARR_DISK_GUARD_WARNING_GIGABYTES = toString diskGuardConfig.warningFreeGigabytes;
            ARR_DISK_GUARD_CRITICAL_GIGABYTES = toString diskGuardConfig.criticalFreeGigabytes;
            ARR_DISK_GUARD_FILL_SERVICE = diskGuardConfig.fillService;
            ARR_DISK_GUARD_CRITICAL_REMINDER_SECONDS = toString diskGuardConfig.criticalReminderSeconds;
            ARR_DISK_GUARD_ALERT_STATE_FILE = "/var/lib/${stateDirectoryName}/disk-guard-alert-state.json";
            ARR_MOUNT_GUARD_ENABLED = if mountGuardConfig.enable then "true" else "false";
            ARR_MOUNT_GUARD_ALERT_STATE_FILE = "/var/lib/${stateDirectoryName}/mount-guard-alert-state.json";
            ARR_DISK_ALERT_SMTP_HOST = diskGuardConfig.alertSmtpHost;
            ARR_DISK_ALERT_SMTP_PORT = toString diskGuardConfig.alertSmtpPort;
            ARR_DISK_ALERT_SMTP_USERNAME = diskGuardConfig.alertSmtpUsername;
            ARR_DISK_ALERT_EMAIL_SENDER = diskGuardConfig.alertEmailSender;
            ARR_DISK_ALERT_EMAIL_RECIPIENT = diskGuardConfig.alertEmailRecipient;
            ARR_DISK_ALERT_APP_PASSWORD_FILE = diskGuardConfig.alertAppPasswordSecretFile;
            ARR_CHAIN_START_RECONCILER_UNITS = lib.concatStringsSep " " arrStackOnDemandSupervisorConfig.chainStartReconcilerUnits;
            ARR_DOWNLOAD_CHAIN_HOLD_UNIT = lib.optionalString (
              arrStackOnDemandSupervisorConfig.downloadChainHoldUnit != null
            ) arrStackOnDemandSupervisorConfig.downloadChainHoldUnit;
            READMEABOOK_URL = readMeABookConfig.url;
            READMEABOOK_UNIT = readMeABookConfig.unit;
            READMEABOOK_USERNAME = readMeABookConfig.username;
            READMEABOOK_PASSWORD_FILE = readMeABookConfig.passwordSecretFile;
          };
          serviceConfig = {
            Type = "oneshot";
            StateDirectory = stateDirectoryName;
            ExecStart = "${pkgs.python3}/bin/python3 ${supervisorPackageDirectory}";
          };
        };

        arr-stack-drive-guard =
          lib.mkIf (mountGuardConfig.enable && mountGuardConfig.dataDeviceUnit != "")
            {
              description = "Shut the arr-stack down the instant its data drive disconnects";
              bindsTo = [ mountGuardConfig.dataDeviceUnit ];
              after = [
                mountGuardConfig.dataDeviceUnit
                "docker.service"
              ]
              ++ lib.optional (mountGuardConfig.dataMountUnit != "") mountGuardConfig.dataMountUnit;
              requires = [ "docker.service" ];
              wantedBy =
                if mountGuardConfig.dataMountUnit != "" then
                  [ mountGuardConfig.dataMountUnit ]
                else
                  [ "multi-user.target" ];
              restartIfChanged = false;
              stopIfChanged = false;
              unitConfig.X-StopOnRemoval = false;
              serviceConfig = {
                Type = "oneshot";
                RemainAfterExit = true;
                ExecStart = driveGuardStartCommand;
                ExecStop = driveGuardStopScript;
              };
            };

        arr-stack-front-ends-compose = lib.mkIf (alwaysOnServices != [ ]) {
          description = "Apply the arr-stack always-on front ends after their Compose declaration is deployed";
          after = [
            "docker.service"
            "network-online.target"
          ]
          ++ frontEndComposeGuardUnits
          ++ mountGuardConfig.composeDeclarationProviderUnits;
          requires = [
            "docker.service"
          ]
          ++ frontEndComposeGuardUnits
          ++ mountGuardConfig.composeDeclarationProviderUnits;
          wants = [ "network-online.target" ];
          wantedBy = [ "multi-user.target" ];
          restartTriggers = [
            ../../../compose.yaml
            ../stack/render_compose.py
          ];
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            ExecStart = frontEndApplyCommand;
          };
        };
      };

      timers.arr-stack-on-demand-supervisor = {
        description = "Poll arr-stack demand and idle state on a fixed interval";
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnBootSec = "5min";
          OnUnitActiveSec = "${toString arrStackOnDemandSupervisorConfig.pollIntervalSeconds}s";
          Unit = "arr-stack-on-demand-supervisor.service";
        };
      };
    };
  };
}
