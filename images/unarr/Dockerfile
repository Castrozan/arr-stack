FROM lscr.io/linuxserver/radarr:6.2.1.10461-ls308@sha256:39da107b5a9371fdaa651bd188049b863716a815385eb3a30d41071b7e1aeb33 AS servarr-ffprobe
FROM ghcr.io/bateman/unarr:main@sha256:daf809ff45cb3d7c340b0b1832627fed0b0eb193c91c889677f16309787be3bb
COPY --from=servarr-ffprobe /app/radarr/bin/ffprobe /usr/local/bin/ffprobe
