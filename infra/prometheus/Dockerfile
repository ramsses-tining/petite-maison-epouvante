# Build Prometheus from the pinned upstream v3.17.0 source with patched Go and x/net.
# UI assets are built from the release's own lockfiles; only runtime binaries are copied.
FROM --platform=$BUILDPLATFORM node:24.21.0-trixie-slim@sha256:db3ae80f5d8df06e04dabdf7b44cbf008d32de168205fa0294444aabbc08c590 AS node
RUN npm install --global pnpm@12.31.0

FROM --platform=$BUILDPLATFORM golang:1.27.5-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50 AS prometheus-builder
ARG TARGETOS
ARG TARGETARCH
ARG PROMETHEUS_MODULE_TAG=v0.317.0
ARG PROMETHEUS_COMMIT=09044a3c117f4690a75518ae0ef591a9c7181939

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/bin/npm /usr/local/bin/npm
COPY --from=node /usr/local/bin/npx /usr/local/bin/npx
COPY --from=node /usr/local/bin/pnpm /usr/local/bin/pnpm
COPY --from=node /usr/local/lib/node_modules/ /usr/local/lib/node_modules/

RUN apt-get update \
    && apt-get install -y --no-install-recommends git make ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
# The v3.17.0 server release has the Go module tag v0.317.0. Keeping that
# tag in build metadata lets Trivy compare the module against patched versions.
RUN git init \
    && git remote add origin https://github.com/prometheus/prometheus.git \
    && git fetch --depth 1 origin "refs/tags/${PROMETHEUS_MODULE_TAG}:refs/tags/${PROMETHEUS_MODULE_TAG}" \
    && git checkout --detach "$PROMETHEUS_MODULE_TAG" \
    && test "$(git rev-parse HEAD)" = "$PROMETHEUS_COMMIT" \
    && test "$(git describe --tags --exact-match HEAD)" = "$PROMETHEUS_MODULE_TAG"

# Build the web UI and modules from the exact source release before compiling the Go binary.
RUN make assets-compress

# The upstream 3.17.0 release pins older Go/x-net versions; keep the exact release
# source while applying the security-fixed x/net module version at build time.
RUN go mod edit -require=golang.org/x/net@v0.65.0 \
    && go mod tidy

RUN mkdir -p /out \
    && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" \
       go build -trimpath -tags netgo,builtinassets \
       -ldflags="-s -w -X github.com/prometheus/common/version.Version=3.17.0 -X github.com/prometheus/common/version.Revision=$PROMETHEUS_COMMIT" \
       -o /out/prometheus ./cmd/prometheus \
    && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" \
       go build -trimpath -tags netgo,builtinassets \
       -ldflags="-s -w -X github.com/prometheus/common/version.Version=3.17.0 -X github.com/prometheus/common/version.Revision=$PROMETHEUS_COMMIT" \
       -o /out/promtool ./cmd/promtool


# Preserve the official distroless runtime's paths, certificates, non-root user and volumes.
FROM prom/prometheus:v3.17.0-distroless@sha256:da69494562e9fa47571082e3f58f1441f39c5056095f374105ba71480a32245e AS runtime
# Copy the binaries from the preceding build stage into the explicitly named runtime stage.
COPY --from=prometheus-builder /out/prometheus /bin/prometheus
COPY --from=prometheus-builder /out/promtool /bin/promtool

# Run the final service as an unprivileged user.
USER nobody
