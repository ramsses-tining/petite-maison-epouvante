# Build a reduced Grafana image from the pinned official distroless release.
# Grafana >=13.2 ships the Prometheus datasource as a standalone plugin under
# data/plugins-bundled. Keep that directory intact: removing it makes the
# provisioned datasource visible while /api/ds/query fails with plugin.notRegistered.

FROM grafana/grafana:13.3.2-distroless@sha256:d9425e704fa9dff189966b827fbc9b63befc5b443999c7b82193f1b1a73c74f7 AS upstream

FROM scratch

# Preserve the complete pinned upstream filesystem, including signed bundled plugins.
COPY --from=upstream / /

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
