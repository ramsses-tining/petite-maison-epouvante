# Grafana is pinned to the official distroless release.
# Grafana >=13.2 distributes the Prometheus datasource as a standalone bundled
# plugin. Keep that plugin, but remove unrelated bundled datasource binaries:
# this project uses Prometheus only and does not need Loki, Tempo, SQL, Jaeger, etc.

FROM grafana/grafana:13.4.1-distroless@sha256:f7c88e29d25c4fa73c4fdce494830fa7141a7ade75d1afcb03df277590eddf4c AS upstream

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

# Rebuild the standalone Prometheus datasource backend from its pinned source.
# Grafana 13.2+ ships this backend as a separate plugin binary; the upstream
# bundled binary still carries golang.org/x/net v0.63.0.
FROM --platform=$BUILDPLATFORM golang:1.27.5-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50 AS prometheus-plugin-builder
ARG TARGETOS
ARG TARGETARCH
ARG PROMETHEUS_DATASOURCE_COMMIT=ac28b1809c893a2308e724d160ad65d81ccb5f3e

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git init \
    && git remote add origin https://github.com/grafana/grafana-prometheus-datasource.git \
    && git fetch --depth 1 origin "$PROMETHEUS_DATASOURCE_COMMIT" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$PROMETHEUS_DATASOURCE_COMMIT"

# Keep the plugin release's dependency graph, overriding only the vulnerable
# x/net version. Its Prometheus module dependency is already at v0.315.1.
RUN go mod edit -require=golang.org/x/net@v0.65.0 \
    && go mod tidy \
    && test "$(go list -m -f '{{.Version}}' golang.org/x/net)" = "v0.65.0" \
    && test "$(go list -m -f '{{.Version}}' github.com/prometheus/prometheus)" = "v0.315.1"

RUN mkdir -p /out \
    && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" \
       go build -trimpath -ldflags="-s -w" \
       -o "/out/gpx_grafana-prometheus-datasource_${TARGETOS}_${TARGETARCH}" ./pkg

# Keep a minimal distroless runtime: no BusyBox shell or package manager.
FROM scratch

COPY --from=plugin-filter /rootfs/ /
COPY --from=prometheus-plugin-builder /out/ /usr/share/grafana/data/plugins-bundled/prometheus/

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
