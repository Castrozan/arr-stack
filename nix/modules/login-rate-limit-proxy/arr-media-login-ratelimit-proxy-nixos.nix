{
  config,
  lib,
  pkgs,
  ...
}:
let
  arrMediaLoginRateLimitProxyConfig = config.custom.arrMediaLoginRateLimitProxy;

  originSubmodule = lib.types.submodule {
    options = {
      listenPort = lib.mkOption {
        type = lib.types.port;
        description = "Loopback port this proxy listens on for one media origin; the Tailscale Funnel targets this port instead of the container so every public request passes through the rate limiter first.";
      };

      upstreamUrl = lib.mkOption {
        type = lib.types.str;
        description = "Loopback URL of the container this origin proxies to, e.g. http://127.0.0.1:8096 for Jellyfin.";
      };

      loginLocationRegexes = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        description = "Case-insensitive nginx location regexes for this origin's authentication endpoints; only these paths carry the strict per-client-IP login rate limit, so media streaming stays unthrottled.";
      };

      coldStart = lib.mkOption {
        type = lib.types.nullOr (
          lib.types.submodule {
            options = {
              displayName = lib.mkOption {
                type = lib.types.str;
                description = "Application name the waking-up page shows.";
              };
              readinessPath = lib.mkOption {
                type = lib.types.str;
                description = "Unauthenticated upstream path that answers 200 once the application serves requests.";
              };
            };
          }
        );
        default = null;
        description = "Set when the upstream is an on-demand listener that boots the application on first connection. A browser page load then probes the readiness path through that listener, which also wakes the application, and while the probe does not answer within ${toString coldStartProbeSeconds}s the browser gets a self-reloading waking-up page instead of a blank wait. Other requests, such as app API calls, wait on the listener as before.";
      };
    };
  };

  coldStartProbeSeconds = 2;
  coldStartReadinessLocation = "/__arr-on-demand-ready";
  coldStartPageName = "__arr-on-demand-starting.html";

  coldStartPage =
    coldStart:
    pkgs.writeTextDir coldStartPageName ''
      <!doctype html>
      <html lang="en">
      <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <meta http-equiv="refresh" content="${toString coldStartProbeSeconds}">
      <title>${coldStart.displayName} is waking up</title>
      <style>
      :root { color-scheme: light dark; font-family: system-ui, sans-serif; }
      body { min-height: 100vh; margin: 0; display: grid; place-items: center; text-align: center; }
      .spinner { width: 2.5rem; height: 2.5rem; margin: 0 auto 1.5rem; border: 0.25rem solid currentColor; border-right-color: transparent; border-radius: 50%; animation: spin 0.9s linear infinite; opacity: 0.6; }
      @keyframes spin { to { transform: rotate(1turn); } }
      p { opacity: 0.7; }
      </style>
      </head>
      <body>
      <main>
      <div class="spinner"></div>
      <h1>${coldStart.displayName} is waking up</h1>
      <p>It sleeps while nobody uses it and takes a few seconds to start. This page reloads by itself.</p>
      </main>
      </body>
      </html>
    '';

  coldStartRootLocationConfig = ''
    auth_request ${coldStartReadinessLocation};
    error_page 500 =503 /${coldStartPageName};
  '';

  coldStartLocations = origin: {
    "= ${coldStartReadinessLocation}" = {
      proxyPass = "${origin.upstreamUrl}${origin.coldStart.readinessPath}";
      extraConfig = ''
        internal;
        if ($arrMediaBrowserNavigation = 0) {
          return 204;
        }
        proxy_pass_request_body off;
        proxy_set_header Content-Length "";
        proxy_connect_timeout ${toString coldStartProbeSeconds}s;
        proxy_read_timeout ${toString coldStartProbeSeconds}s;
      '';
    };
    "= /${coldStartPageName}" = {
      root = coldStartPage origin.coldStart;
      extraConfig = ''
        internal;
        add_header Cache-Control "no-store" always;
        add_header Retry-After "${toString coldStartProbeSeconds}" always;
      '';
    };
  };

  commonProxyExtraConfig = ''
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header Accept-Encoding "";
    sub_filter_once off;
    sub_filter_types application/javascript text/javascript text/x-component;
    sub_filter 'rel="manifest"' 'rel="manifest" crossorigin="use-credentials"';
    sub_filter '"rel":"manifest"' '"rel":"manifest","crossorigin":"use-credentials"';
    sub_filter '\\\"rel\\\":\\\"manifest\\\",\\\"href\\\":\\\"/manifest.json\\\",\\\"crossOrigin\\\":\\\"''${arrMediaManifestDollar}undefined\\\"' '\\\"rel\\\":\\\"manifest\\\",\\\"href\\\":\\\"/manifest.json\\\",\\\"crossOrigin\\\":\\\"use-credentials\\\"';
    proxy_buffering off;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
  '';

  loginLocationExtraConfig = ''
    limit_req zone=arrMediaLogin burst=${toString arrMediaLoginRateLimitProxyConfig.loginBurst} nodelay;
    limit_req_status 429;
  '';

  makeLoginLocation = upstreamUrl: regex: {
    name = "~* ${regex}";
    value = {
      proxyPass = upstreamUrl;
      proxyWebsockets = false;
      extraConfig = loginLocationExtraConfig + commonProxyExtraConfig;
    };
  };

  makeOriginVirtualHost = origin: {
    name = "arr-media-ratelimit-origin-${toString origin.listenPort}";
    value = {
      listen = [
        {
          addr = "127.0.0.1";
          port = origin.listenPort;
          ssl = false;
        }
      ];
      locations = {
        "/" = {
          proxyPass = origin.upstreamUrl;
          proxyWebsockets = true;
          extraConfig = ''
            limit_conn arrMediaConnections ${toString arrMediaLoginRateLimitProxyConfig.maxConnectionsPerClient};
          ''
          + lib.optionalString (origin.coldStart != null) coldStartRootLocationConfig
          + commonProxyExtraConfig;
        };
      }
      // lib.optionalAttrs (origin.coldStart != null) (coldStartLocations origin)
      // lib.listToAttrs (map (makeLoginLocation origin.upstreamUrl) origin.loginLocationRegexes);
    };
  };
in
{
  options.custom.arrMediaLoginRateLimitProxy = {
    enable = lib.mkEnableOption "a loopback nginx reverse proxy in front of the funnel-exposed media origins that rate-limits their login endpoints per real client IP, recovered from the Tailscale Funnel's X-Forwarded-For header, so a credential brute force or volumetric login flood is throttled before it reaches the loginless containers";

    loginRequestsPerMinute = lib.mkOption {
      type = lib.types.int;
      default = 15;
      description = "Sustained login attempts allowed per real client IP per minute before the proxy answers 429; the funnel hides client IPs from the host firewall, so this L7 limit is the enforcement point fail2ban cannot be.";
    };

    loginBurst = lib.mkOption {
      type = lib.types.int;
      default = 10;
      description = "Momentary burst of login attempts a single client IP may spend before the sustained per-minute rate applies.";
    };

    maxConnectionsPerClient = lib.mkOption {
      type = lib.types.int;
      default = 50;
      description = "Concurrent connections a single real client IP may hold open across an origin, blunting a volumetric connection flood without throttling the many short requests normal media streaming makes.";
    };

    origins = lib.mkOption {
      type = lib.types.listOf originSubmodule;
      default = [ ];
      description = "The funnel-exposed media origins fronted by the rate-limiting proxy, each pinning a loopback listen port to a container upstream and its login endpoint regexes.";
    };
  };

  config = lib.mkIf arrMediaLoginRateLimitProxyConfig.enable {
    services.nginx = {
      enable = true;
      package = import ./nginx-package.nix { inherit pkgs; };
      recommendedProxySettings = true;
      recommendedOptimisation = true;
      clientMaxBodySize = "512m";
      appendHttpConfig = ''
        geo $arrMediaManifestDollar {
          default "$";
        }
        set_real_ip_from 127.0.0.1;
        real_ip_header X-Forwarded-For;
        map $remote_addr $arrMediaRateLimitKey {
          default $remote_addr;
          "~^(?<ipv4address>[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)$" $ipv4address;
          "~*^(?<ipv6prefix>[0-9a-f]+:[0-9a-f]+:[0-9a-f]+:[0-9a-f]+):" "$ipv6prefix::";
        }
        limit_req_zone $arrMediaRateLimitKey zone=arrMediaLogin:10m rate=${toString arrMediaLoginRateLimitProxyConfig.loginRequestsPerMinute}r/m;
        limit_conn_zone $arrMediaRateLimitKey zone=arrMediaConnections:10m;
        map "$request_method:$http_accept" $arrMediaBrowserNavigation {
          default 0;
          "~*^GET:.*text/html" 1;
        }
      '';
      virtualHosts = lib.listToAttrs (
        map makeOriginVirtualHost arrMediaLoginRateLimitProxyConfig.origins
      );
    };
  };
}
