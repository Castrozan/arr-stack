{
  config,
  lib,
  pkgs,
  ...
}:
let
  settings = config.services.arrStack;
  secret = name: settings.secrets.${name}.file or "";
  homeUnit = "home-manager-${settings.user}.service";
  stack = settings.directory;
  alwaysOnStackUnits = [
    "arr-stack-front-ends-compose.service"
  ]
  ++ lib.optional (
    settings.dataMountUnit != null && settings.dataDeviceUnit != null
  ) "arr-stack-drive-guard.service";
  downloadChainStackUnits = lib.optionals settings.keepChainAlwaysOn alwaysOnStackUnits;
  audiobooksEnabled = secret "audiobookshelfPassword" != "" && secret "readmeabookPassword" != "";
  chainReconcilerUnits = [
    "arr-config-provisioner"
  ]
  ++ lib.optional audiobooksEnabled "arr-audiobook-provisioner";
  downloadChainRunning = pkgs.writeShellScript "arr-download-chain-running" ''
    for container in arr-unarr arr-prowlarr arr-qbittorrent; do
      [ "$(${pkgs.docker}/bin/docker inspect --format '{{.State.Running}}' "$container" 2>/dev/null)" = true ] || exit 1
    done
  '';
  onDemandComposeServices = lib.concatMap (frontEnd: frontEnd.composeServices) (
    lib.attrValues settings.onDemandFrontEnds
  );
  supervisorReadUrl =
    service: alwaysOnUrl:
    if settings.onDemandFrontEnds ? ${service} then
      "http://127.0.0.1:${toString settings.onDemandFrontEnds.${service}.backendPort}"
    else
      alwaysOnUrl;
in
{
  config = lib.mkIf settings.enable {
    systemd.services = lib.mkMerge [
      (lib.mkIf (!settings.keepChainAlwaysOn) (
        lib.genAttrs chainReconcilerUnits (_: {
          serviceConfig.ExecCondition = "${downloadChainRunning}";
        })
      ))
      (lib.mkIf (settings.onDemandFrontEndUnits ? jellyfin) {
        jellyfin-subtitle-extraction-warmer.serviceConfig.ExecCondition = "${pkgs.systemd}/bin/systemctl is-active --quiet ${settings.onDemandFrontEndUnits.jellyfin}";
      })
    ];
    custom = {
      arrMediaTailscaleFunnel = {
        enable = true;
        funnels = [ ];
      };
      arrStackOnDemandSupervisor = {
        enable = true;
        stackHomeDirectory = stack;
        inherit (settings) keepChainAlwaysOn;
        chainStartReconcilerUnits = lib.optionals (!settings.keepChainAlwaysOn) (
          map (unit: "${unit}.service") chainReconcilerUnits
        );
        jellyseerrUrl = supervisorReadUrl "jellyseerr" "http://127.0.0.1:5055";
        jellyseerrUnit = settings.onDemandFrontEndUnits.jellyseerr or "";
        readMeABook = lib.mkIf audiobooksEnabled {
          url = supervisorReadUrl "readmeabook" "http://${settings.bindAddress}:3030";
          unit = settings.onDemandFrontEndUnits.readmeabook or "";
          username = settings.loginUsername;
          passwordSecretFile = secret "readmeabookPassword";
        };
        diskGuard = {
          path = "${stack}/data";
          alertSmtpUsername = settings.smtp.username;
          alertEmailSender = settings.smtp.sender;
          alertEmailRecipient = settings.smtp.recipient;
          alertAppPasswordSecretFile = secret "smtpPassword";
        };
        mountGuard = {
          enable = settings.dataMountUnit != null && settings.dataDeviceUnit != null;
          dataDeviceUnit = if settings.dataDeviceUnit == null then "" else settings.dataDeviceUnit;
          dataMountUnit = if settings.dataMountUnit == null then "" else settings.dataMountUnit;
          composeDeclarationProviderUnits = [ homeUnit ];
          frontEndServices = lib.subtractLists onDemandComposeServices [
            "jellyfin"
            "jellyseerr"
            "suwayomi"
            "flaresolverr"
            "audiobookshelf"
            "readmeabook"
          ];
        };
      };
      jellyseerrEmailNotifications = {
        enable = secret "smtpPassword" != "";
        jellyseerrSettingsFile = "${stack}/config/jellyseerr/settings.json";
        senderAddress = settings.smtp.sender;
        smtpUsername = settings.smtp.username;
        appPasswordSecretFile = secret "smtpPassword";
        notificationTypesBitmask = 142;
      };
      arrConfigProvisioner = {
        enable = true;
        stackHomeDirectory = stack;
        qbittorrentPasswordSecretFile = secret "qbittorrentPassword";
        samaritanoApiKeySecretFile = secret "samaritanoApiKey";
        inherit (settings) loginUsername;
        radarrPasswordSecretFile = secret "radarrPassword";
        sonarrPasswordSecretFile = secret "sonarrPassword";
        prowlarrPasswordSecretFile = secret "prowlarrPassword";
        downloadChainProviderUnits = downloadChainStackUnits;
      };
      arrDownloadCleanup = {
        enable = true;
        stackHomeDirectory = stack;
        qbittorrentPasswordSecretFile = secret "qbittorrentPassword";
        jellyfinApiKeySecretFile = secret "jellyfinApiKey";
        downloadChainProviderUnits = downloadChainStackUnits;
      };
      jellyfinLibraryAccessProvisioner = {
        enable = true;
        jellyfinApiKeySecretFile = secret "jellyfinApiKey";
        libraryPathProviderUnits = [ homeUnit ];
      };
      jellyfinSubtitleExtractionWarmer = {
        enable = true;
        jellyfinApiKeySecretFile = secret "jellyfinApiKey";
        jellyfinDataDirectory = "${stack}/config/jellyfin/data/data";
      };
      jellyseerrAccountPermissionProvisioner = {
        enable = true;
        jellyfinApiKeySecretFile = secret "jellyfinApiKey";
        jellyseerrSettingsFile = "${stack}/config/jellyseerr/settings.json";
        serviceProviderUnits = alwaysOnStackUnits;
        orderedBeforeUnits = [ "jellyseerr-private-request-routing-provisioner.service" ];
      };
      jellyseerrPrivateRequestRoutingProvisioner = {
        enable = true;
        jellyfinApiKeySecretFile = secret "jellyfinApiKey";
        jellyseerrSettingsFile = "${stack}/config/jellyseerr/settings.json";
        rootFolderProviderUnits = [ "arr-config-provisioner.service" ];
      };
      bazarrAuthProvisioner = {
        enable = true;
        configFile = "${stack}/config/bazarr/config/config.yaml";
        containerName = "arr-bazarr";
        inherit (settings) loginUsername;
        passwordSecretFile = secret "bazarrPassword";
      };
      audiobookProvisioner = {
        enable = audiobooksEnabled;
        audiobookshelfBaseUrl = "http://${settings.bindAddress}:13378";
        readmeabookBaseUrl = "http://${settings.bindAddress}:3030";
        prowlarrBaseUrl = "http://${settings.bindAddress}:9696";
        prowlarrConfigFile = "${stack}/config/prowlarr/config.xml";
        passwordFile = secret "audiobookshelfPassword";
        downloadPasswordFile = secret "qbittorrentPassword";
        readmeabookPasswordFile = secret "readmeabookPassword";
        username = settings.loginUsername;
      };
    };
  };
}
