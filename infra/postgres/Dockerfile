FROM postgres:18.7-alpine3.23

# Mettre à niveau les paquets Alpine et retirer gosu :
# le service Compose démarre directement sous l'utilisateur postgres.
RUN apk upgrade --no-cache \
    && rm -f /usr/local/bin/gosu

USER postgres
