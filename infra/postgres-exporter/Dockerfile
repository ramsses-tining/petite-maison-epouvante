# Rebuild the pinned postgres_exporter source with patched Go and x/net.
FROM --platform=$BUILDPLATFORM golang:1.27.5-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50 AS build
ARG TARGETOS
ARG TARGETARCH
ARG EXPORTER_COMMIT=05ec47a115a2c5d813e64c664213a88682fc8dc7

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git init \
    && git remote add origin https://github.com/prometheus-community/postgres_exporter.git \
    && git fetch --depth 1 origin "$EXPORTER_COMMIT" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$EXPORTER_COMMIT"

RUN go mod edit -require=golang.org/x/net@v0.65.0 \
    && go mod tidy \
    && mkdir -p /out \
    && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" \
       go build -trimpath -tags netgo -ldflags="-s -w" \
       -o /out/postgres_exporter ./cmd/postgres_exporter \
    && go version -m /out/postgres_exporter | grep -F 'golang.org/x/net v0.65.0'

# Retain the upstream image's minimal BusyBox runtime, certificates, nobody user and entrypoint.
FROM prometheuscommunity/postgres-exporter:v0.21.1@sha256:3b8e05a84282cd1199ad2fb6c66f362738bf4c68c1547d8f4226a34a7dd6d8d7
COPY --from=build /out/postgres_exporter /bin/postgres_exporter

# Run the final service as an unprivileged user.
USER nobody
