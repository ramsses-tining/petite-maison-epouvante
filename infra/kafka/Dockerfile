# Local-only hardening layer for the Apache Kafka Native development broker.
# Apache Kafka Native is used only by the optional Compose/CI profile.
FROM apache/kafka-native:4.4.0@sha256:11fde816adf384402de9f3e57aeaf2c3722ba0671610247817688d07441714b4

USER root

# Pin the fixed Alpine package revisions reported by Trivy for the upstream
# Kafka Native 4.4.0 image (Alpine 3.24.2).
RUN apk add --no-cache --upgrade \
    busybox=1.37.0-r32 \
    busybox-binsh=1.37.0-r32 \
    ssl_client=1.37.0-r32 \
    libcrypto3=3.5.10-r0 \
    libssl3=3.5.10-r0 \
    musl=1.2.6-r3 \
    musl-utils=1.2.6-r3

USER appuser
