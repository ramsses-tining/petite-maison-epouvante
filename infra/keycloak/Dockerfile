# Keycloak 26.8.2 reconstruit avec les paquets UBI9 mis à jour.
# Les deux images Red Hat sont épinglées par version et digest OCI.
FROM redhat/ubi9:9.9-1796086884@sha256:d23de56b875028e6e557a45a635792feecae22f74fe7794dba41198cae0cc16b AS ubi-micro-build

ARG KEYCLOAK_VERSION=26.8.2
ARG GUAVA_VERSION=33.8.0-jre

RUN dnf upgrade -y --refresh \
    && dnf install -y --refresh tar gzip curl-minimal unzip \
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

# Guava 33.8.0-jre corrige CVE-2026-102554 et intègre le durcissement
# contre le hash flooding de CVE-2026-118042.
# Téléchargement par miroirs Maven Central avec vérification SHA-256.
RUN set -eux; \
    artifact_path="com/google/guava/guava/${GUAVA_VERSION}/guava-${GUAVA_VERSION}.jar"; \
    downloaded=false; \
    for mirror in \
      "https://maven-central-eu.storage-download.googleapis.com/maven2" \
      "https://maven-central.storage-download.googleapis.com/maven2" \
      "https://repo.maven.apache.org/maven2"; do \
      rm -f /tmp/guava.jar /tmp/guava.jar.sha256; \
      echo "Tentative de téléchargement Guava depuis ${mirror}"; \
      if curl --fail --silent --show-error --location --retry 2 --retry-all-errors "${mirror}/${artifact_path}" --output /tmp/guava.jar \
        && curl --fail --silent --show-error --location --retry 2 --retry-all-errors "${mirror}/${artifact_path}.sha256" --output /tmp/guava.jar.sha256; then \
        expected_sha256="$(grep -Eo '^[[:xdigit:]]{64}' /tmp/guava.jar.sha256 | head -n 1)"; \
        actual_sha256="$(sha256sum /tmp/guava.jar | awk '{ print $1 }')"; \
        if [ -n "${expected_sha256}" ] && [ "${actual_sha256}" = "${expected_sha256}" ]; then \
          echo "Guava ${GUAVA_VERSION} vérifiée : SHA-256 ${actual_sha256}"; \
          downloaded=true; \
          break; \
        fi; \
        echo "Checksum Guava invalide depuis ${mirror}"; \
      fi; \
    done; \
    test "${downloaded}" = true; \
    guava_target="/opt/keycloak/lib/lib/main/com.google.guava.guava-33.6.0-jre.jar"; \
    test -f "${guava_target}"; \
    unzip -p /tmp/guava.jar META-INF/maven/com.google.guava/guava/pom.properties | grep -Fx "version=${GUAVA_VERSION}"; \
    install -m 0644 /tmp/guava.jar "${guava_target}"; \
    rm -f /tmp/guava.jar /tmp/guava.jar.sha256

COPY ubi-null.sh /tmp/ubi-null.sh

# Installe Java et son arbre de dépendances depuis les dépôts UBI9 actualisés.
RUN bash /tmp/ubi-null.sh java-21-openjdk-headless glibc-langpack-en findutils

FROM redhat/ubi9-micro:9.9@sha256:dbd325b96bcd432dd42816d31412bdf1dc0fb973b79ed310344bc23c76c068db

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

LABEL org.opencontainers.image.title="Keycloak for Petite Maison de l'Épouvante" \
      org.opencontainers.image.source="https://github.com/keycloak/keycloak" \
      org.opencontainers.image.version="26.8.2-pme.2"
