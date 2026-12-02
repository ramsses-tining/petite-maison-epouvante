FROM postgres:19.0-alpine3.23@sha256:40ad7e457013448b5522c6c5d30dccb8248959c41adc0e56c1785be4293bbd67

# Mettre à niveau les paquets Alpine et retirer gosu :
# le service Compose démarre directement sous l'utilisateur postgres.
RUN apk upgrade --no-cache \
    && rm -f /usr/local/bin/gosu

USER postgres

LABEL org.opencontainers.image.title="Petite Maison de l'Épouvante PostgreSQL" \
      org.opencontainers.image.version="18.7.0-pme.1"
