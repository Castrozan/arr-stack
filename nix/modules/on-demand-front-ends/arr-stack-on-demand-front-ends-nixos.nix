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
  composeCommand =
    subcommand:
    pkgs.writeShellScript "arr-stack-on-demand-compose" ''
      ${pkgs.docker-compose}/bin/docker-compose \
        --file ${stackHome}/docker-compose.yml \
        --env-file ${stackHome}/.env \
        --project-directory ${stackHome} \
        --project-name ${supervisorSettings.composeProjectName} \
        ${subcommand}
    '';
  onDemandUnit =
    name: frontEnd:
    let
      composeServiceNames = lib.concatStringsSep " " frontEnd.composeServices;
      dataDeviceUnits = lib.optional (mountGuard.dataDeviceUnit != "") mountGuard.dataDeviceUnit;
      dataMountUnits = lib.optional (mountGuard.dataMountUnit != "") mountGuard.dataMountUnit;
    in
    {
      description = "Run the on-demand arr-stack front end ${name} only while it is in use";
      after = [
        "docker.service"
      ]
      ++ dataDeviceUnits
      ++ dataMountUnits
      ++ mountGuard.composeDeclarationProviderUnits
      ++ requiredFrontEndUnits name frontEnd;
      requires = [
        "docker.service"
      ]
      ++ mountGuard.composeDeclarationProviderUnits
      ++ requiredFrontEndUnits name frontEnd;
      bindsTo = dataDeviceUnits;
      restartIfChanged = false;
      unitConfig.StopWhenUnneeded = true;
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        TimeoutStartSec = "330s";
        ExecStart = composeCommand "up --detach --wait --wait-timeout 300 ${composeServiceNames}";
        ExecStop = composeCommand "stop --timeout 30 ${composeServiceNames}";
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
    systemd.services = lib.mapAttrs' (
      name: frontEnd: lib.nameValuePair "arr-stack-on-demand-${name}" (onDemandUnit name frontEnd)
    ) settings.onDemandFrontEnds;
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
