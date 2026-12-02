FROM postgres:18.7-bookworm

# Le conteneur tourne directement sous postgres : gosu n'est donc pas utilisé.
# Supprimer aussi la clé privée snakeoil créée par Debian, qui n'est pas utilisée par PostgreSQL.
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -f /usr/local/bin/gosu \
        /etc/ssl/private/ssl-cert-snakeoil.key \
        /etc/ssl/certs/ssl-cert-snakeoil.pem \
    && rm -rf /var/lib/apt/lists/*

USER postgres
