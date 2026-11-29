{
  config,
  lib,
  pkgs,
  ...
}:
let
  settings = config.services.stremioWeb;
  stringOption =
    description:
    lib.mkOption {
      type = lib.types.str;
      inherit description;
    };
  stremioWebPort = "43212";
  stremioStreamingServerUrl = "http://${settings.bindAddress}:11470/";
  stremioCometUrl = "http://${settings.bindAddress}:43214";
  stremioGatewayPackageDirectory = ./scripts/stremio_gateway;
  stremioWeb = pkgs.fetchzip {
    url = "https://github.com/Stremio/stremio-web/releases/download/v5.0.0-beta.39/stremio-web.zip";
    hash = "sha256-8x7sDMh75Z1p6CV1lnmrOz8y+J/hz6ka0j26K0/G/l0=";
  };
in
{
  options.services.stremioWeb = {
    bindAddress = stringOption "Address for the Stremio Web listener and private service endpoints.";
    publicWebUrl = stringOption "Public URL of Stremio Web.";
    prowlarrConfigFile = stringOption "Path to the Prowlarr configuration file.";
    torboxApiKeyFile = stringOption "Path to the decrypted TorBox API key.";
    torboxApiKeyEncryptedSource = stringOption "Path to the encrypted TorBox API key used to trigger service restarts.";
  };

  config.systemd.user = {
    services.stremio-web = {
      Unit = {
        Description = "Private Stremio Web and stream addon gateway";
        After = [ "network-online.target" ];
        Wants = [ "network-online.target" ];
        StartLimitIntervalSec = 0;
        X-Restart-Triggers = [ "${settings.torboxApiKeyEncryptedSource}" ];
      };

      Service = {
        ExecStart = "${pkgs.python3}/bin/python3 ${stremioGatewayPackageDirectory}";
        Restart = "on-failure";
        RestartSec = "5s";
        Environment = [
          "PYTHONUNBUFFERED=1"
          "STREMIO_BIND_ADDRESS=${settings.bindAddress}"
          "STREMIO_WEB_PORT=${stremioWebPort}"
          "STREMIO_PUBLIC_WEB_URL=${settings.publicWebUrl}"
          "STREMIO_WEB_ROOT=${stremioWeb}"
          "STREMIO_TAILNET_STREAMING_SERVER_URL=${stremioStreamingServerUrl}"
          "STREMIO_COMET_URL=${stremioCometUrl}"
          "STREMIO_TORBOX_API_KEY_FILE=${settings.torboxApiKeyFile}"
          "STREMIO_PROWLARR_URL=http://${settings.bindAddress}:9696"
          "STREMIO_PROWLARR_CONFIG_FILE=${settings.prowlarrConfigFile}"
          "STREMIO_METADATA_URL=https://v3-cinemeta.strem.io"
        ];
      };

      Install.WantedBy = [ "default.target" ];
    };

    startServices = "sd-switch";
  };
}
