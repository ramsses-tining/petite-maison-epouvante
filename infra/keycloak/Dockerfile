# Keycloak 26.8.2 : image reconstruite avec les mises à jour UBI9
# Le script ubi-null.sh et la structure proviennent du Dockerfile amont Keycloak 26.8.2.
FROM registry.access.redhat.com/ubi9:latest AS ubi-micro-build

ARG KEYCLOAK_VERSION=26.8.2

RUN dnf upgrade -y --refresh \
    && dnf install -y --refresh tar gzip \
    && dnf clean all \
    && rm -rf /var/cache/dnf

ADD --checksum=sha256:dd124787283918bc597628887168333465ee2a811a389e0003569e52be7e487f \
    https://github.com/keycloak/keycloak/releases/download/26.8.2/keycloak-26.8.2.tar.gz \
    /tmp/keycloak/keycloak-26.8.2.tar.gz

RUN tar -xzf /tmp/keycloak/keycloak-26.8.2.tar.gz -C /tmp/keycloak \
    && rm -f /tmp/keycloak/keycloak-26.8.2.tar.gz \
    && mv /tmp/keycloak/keycloak-26.8.2 /opt/keycloak \
    && mkdir -p /opt/keycloak/data \
    && chmod -R g+rwX /opt/keycloak

COPY ubi-null.sh /tmp/ubi-null.sh

# Installe Java et son arbre de dépendances depuis les dépôts UBI9 actualisés.
RUN bash /tmp/ubi-null.sh java-21-openjdk-headless glibc-langpack-en findutils

FROM registry.access.redhat.com/ubi9-micro:latest

ENV LANG=en_US.UTF-8
ENV KC_RUN_IN_CONTAINER=true

COPY --from=ubi-micro-build /tmp/null/rootfs/ /
COPY --from=ubi-micro-build --chown=1000:0 /opt/keycloak /opt/keycloak

RUN echo "keycloak:x:0:root" >> /etc/group \
    && echo "keycloak:x:1000:0:keycloak user:/opt/keycloak:/sbin/nologin" >> /etc/passwd

USER 1000

EXPOSE 8080
EXPOSE 8443
EXPOSE 9000

ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]

LABEL org.opencontainers.image.title="Keycloak 26.8.2 - UBI9 security refresh" \
      org.opencontainers.image.source="https://github.com/keycloak/keycloak" \
      org.opencontainers.image.version="26.8.2"
