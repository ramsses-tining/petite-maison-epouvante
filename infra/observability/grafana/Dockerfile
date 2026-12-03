# Build a reduced Grafana image from the pinned official distroless release.
# The dashboard only uses Grafana core panels and the built-in Prometheus datasource;
# optional bundled plugins (Tempo, Loki, etc.) are not needed in this project.

FROM grafana/grafana:13.3.2-distroless@sha256:d9425e704fa9dff189966b827fbc9b63befc5b443999c7b82193f1b1a73c74f7 AS upstream

FROM busybox:1.37.0@sha256:bdf57e528e45e4433820e045b29b4597825a1c9e38353532d90a01445013f82e AS sanitize

COPY --from=upstream / /rootfs/

# Remove unused third-party plugins and their standalone Go binaries.
# Keep the Grafana server, configuration, core assets and datasource implementation.
RUN rm -rf /rootfs/usr/share/grafana/data/plugins-bundled \
    && mkdir -p /rootfs/usr/share/grafana/data/plugins-bundled

FROM scratch

COPY --from=sanitize /rootfs/ /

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
