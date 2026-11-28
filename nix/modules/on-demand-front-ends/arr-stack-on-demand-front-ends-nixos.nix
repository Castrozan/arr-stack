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
      ++ mountGuard.composeDeclarationProviderUnits;
      requires = [ "docker.service" ] ++ mountGuard.composeDeclarationProviderUnits;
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
  config = lib.mkIf settings.enable {
    systemd.services = lib.mapAttrs' (
      name: frontEnd: lib.nameValuePair "arr-stack-on-demand-${name}" (onDemandUnit name frontEnd)
    ) settings.onDemandFrontEnds;
  };
}
