FROM postgres:18.7-alpine3.23@sha256:f3ee138d5fce80ffaeb315b8bea7610f0c4f2304fb2aceb4ec8e457b92fc41a0

# Mettre à niveau les paquets Alpine et retirer gosu :
# le service Compose démarre directement sous l'utilisateur postgres.
RUN apk upgrade --no-cache \
    && rm -f /usr/local/bin/gosu

USER postgres

LABEL org.opencontainers.image.title="Petite Maison de l'Épouvante PostgreSQL" \
      org.opencontainers.image.version="18.7.0-pme.1"
