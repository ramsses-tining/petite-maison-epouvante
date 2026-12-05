# Grafana is pinned to the official distroless release.
# Grafana >=13.2 distributes the Prometheus datasource as a standalone bundled
# plugin. Keep that plugin, but remove unrelated bundled datasource binaries:
# this project uses Prometheus only and does not need Loki, Tempo, SQL, Jaeger, etc.

FROM grafana/grafana:13.3.2-distroless@sha256:d9425e704fa9dff189966b827fbc9b63befc5b443999c7b82193f1b1a73c74f7 AS upstream

# Use a pinned, temporary BusyBox stage to prune unused bundled plugins.
# BusyBox is not copied into the final runtime image.
FROM busybox:1.37.0@sha256:bdf57e528e45e4433820e045b29b4597825a1c9e38353532d90a01445013f82e AS plugin-filter

COPY --from=upstream / /rootfs

RUN set -eu; \
    plugins="/rootfs/usr/share/grafana/data/plugins-bundled"; \
    test -d "$plugins/prometheus"; \
    for plugin in "$plugins"/*; do \
      if [ "${plugin##*/}" != "prometheus" ]; then \
        rm -rf "$plugin"; \
      fi; \
    done; \
    set -- "$plugins"/*; \
    test "$#" -eq 1; \
    test "${1##*/}" = "prometheus"

# Keep a minimal distroless runtime: no BusyBox shell or package manager.
FROM scratch

COPY --from=plugin-filter /rootfs/ /

ENV PATH="/usr/share/grafana/bin:${PATH}" \
    HOME="/usr/share/grafana" \
    GF_PATHS_CONFIG="/etc/grafana/grafana.ini" \
    GF_PATHS_DATA="/var/lib/grafana" \
    GF_PATHS_HOME="/usr/share/grafana" \
    GF_PATHS_LOGS="/var/log/grafana" \
    GF_PATHS_PLUGINS="/var/lib/grafana/plugins" \
    GF_PATHS_PROVISIONING="/etc/grafana/provisioning"

USER 472:0
EXPOSE 3000

ENTRYPOINT ["/usr/share/grafana/bin/grafana", "server", "--homepath=/usr/share/grafana", "--config=/etc/grafana/grafana.ini", "--packaging=docker"]
CMD ["cfg:default.log.mode=console"]
