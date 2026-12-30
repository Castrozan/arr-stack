{
  config,
  lib,
  pkgs,
  ...
}:
let
  settings = config.services.arrStack;
  supervisorSettings = config.custom.arrStackOnDemandSupervisor;
  mountGuard = supervisorSettings.mountGuard;
  stackHome = supervisorSettings.stackHomeDirectory;
  frontEndUnit = name: "arr-stack-on-demand-${name}.service";
  composeServiceRequirements = {
    jellyseerr = [ "jellyfin" ];
    readmeabook = [ "audiobookshelf" ];
  };
  downloadChainFrontEndServices = [
    "jellyfin"
    "jellyseerr"
    "audiobookshelf"
    "readmeabook"
  ];
  frontEndNamesRunning =
    composeServices:
    lib.attrNames (
      lib.filterAttrs (
        _: frontEnd: lib.intersectLists composeServices frontEnd.composeServices != [ ]
      ) settings.onDemandFrontEnds
    );
  requiredFrontEndUnits =
    name: frontEnd:
    map frontEndUnit (
      lib.remove name (
        frontEndNamesRunning (
          lib.concatMap (service: composeServiceRequirements.${service} or [ ]) frontEnd.composeServices
        )
      )
    );
  downloadChainHoldUnits = map frontEndUnit (frontEndNamesRunning downloadChainFrontEndServices);
  downloadChainHoldTarget = "arr-stack-download-chain-front-ends.target";
  settleUnit = "arr-stack-on-demand-front-ends-settle.service";
  composeWrapper = pkgs.writeShellScript "arr-stack-on-demand-compose" ''
    exec ${pkgs.docker-compose}/bin/docker-compose \
      --file ${stackHome}/docker-compose.yml \
      --env-file ${stackHome}/.env \
      --project-directory ${stackHome} \
      --project-name ${supervisorSettings.composeProjectName} \
      "$@"
  '';
  hibernationCommand =
    action: arguments:
    lib.escapeShellArgs (
      [
        "${pkgs.python3}/bin/python3"
        "${./scripts/front_end_hibernation}"
        action
        "--compose"
        "${composeWrapper}"
        "--docker"
        "${pkgs.docker}/bin/docker"
        "--project"
        supervisorSettings.composeProjectName
      ]
      ++ arguments
    );
  onDemandUnit =
    name: frontEnd:
    let
      dataDeviceUnits = lib.optional (mountGuard.dataDeviceUnit != "") mountGuard.dataDeviceUnit;
      dataMountUnits = lib.optional (mountGuard.dataMountUnit != "") mountGuard.dataMountUnit;
    in
    {
      description = "Run the on-demand arr-stack front end ${name} only while it is in use";
      after = [
        "docker.service"
        settleUnit
      ]
      ++ dataDeviceUnits
      ++ dataMountUnits
      ++ mountGuard.composeDeclarationProviderUnits;
      requires = [
        "docker.service"
      ]
      ++ mountGuard.composeDeclarationProviderUnits
      ++ requiredFrontEndUnits name frontEnd;
      bindsTo = dataDeviceUnits;
      restartIfChanged = false;
      unitConfig = {
        StopWhenUnneeded = true;
        StartLimitIntervalSec = 0;
      };
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        TimeoutStartSec = "330s";
        Restart = "on-failure";
        RestartMode = "direct";
        RestartSec = "1s";
        RestartSteps = 6;
        RestartMaxDelaySec = "60s";
        ExecStart = hibernationCommand "wake" frontEnd.composeServices;
        ExecStop = hibernationCommand "hibernate" frontEnd.composeServices;
      };
    };
in
{
  options.services.arrStack.onDemandFrontEndUnits = lib.mkOption {
    type = lib.types.attrsOf lib.types.str;
    readOnly = true;
    default = lib.listToAttrs (
      lib.concatLists (
        lib.mapAttrsToList (
          name: frontEnd:
          map (service: lib.nameValuePair service (frontEndUnit name)) frontEnd.composeServices
        ) settings.onDemandFrontEnds
      )
    );
    description = "The systemd unit that runs each on-demand compose service, keyed by compose service. A service absent here runs under arr-stack-front-ends-compose.service.";
  };

  config = lib.mkIf settings.enable {
    systemd.services =
      lib.mapAttrs' (
        name: frontEnd: lib.nameValuePair "arr-stack-on-demand-${name}" (onDemandUnit name frontEnd)
      ) settings.onDemandFrontEnds
      // lib.optionalAttrs (settings.onDemandFrontEnds != { }) {
        ${lib.removeSuffix ".service" settleUnit} = {
          description = "Stop the on-demand front ends docker revives while nobody uses them";
          after = [ "docker.service" ] ++ mountGuard.composeDeclarationProviderUnits;
          partOf = [ "docker.service" ];
          wantedBy = [ "docker.service" ];
          restartIfChanged = false;
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            ExecStart = lib.mapAttrsToList (
              name: frontEnd:
              hibernationCommand "settle" (
                [
                  "--unit"
                  (frontEndUnit name)
                ]
                ++ frontEnd.composeServices
              )
            ) settings.onDemandFrontEnds;
          };
        };
      };
    systemd.targets = lib.mkIf (downloadChainHoldUnits != [ ]) {
      ${lib.removeSuffix ".target" downloadChainHoldTarget} = {
        description = "Hold the on-demand front ends that import and announce downloads while the download chain runs";
        wants = downloadChainHoldUnits;
        after = downloadChainHoldUnits;
      };
    };
    custom.arrStackOnDemandSupervisor.downloadChainHoldUnit = lib.mkIf (
      downloadChainHoldUnits != [ ]
    ) downloadChainHoldTarget;
  };
}
