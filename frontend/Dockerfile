FROM node:26.14.0-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389

WORKDIR /app

# Correctifs Debian épinglés pour zstd et OpenSSL ; aucun paquet système flottant.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libc-bin=2.41-12+deb13u6 \
        libc6=2.41-12+deb13u6 \
        libzstd1=1.5.7+dfsg-1+deb13u1 \
        libssl3t64=3.5.10-1~deb13u1 \
        openssl-provider-legacy=3.5.10-1~deb13u1 \
        login.defs=1:4.17.5-0+deb13u1 \
        passwd=1:4.17.5-0+deb13u1 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /app/dist \
    && chown -R node:node /app

USER node

COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# npm n'est requis que pendant la construction de l'image.
USER root
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx /home/node/.npm
USER node

COPY --chown=node:node . .

ENV NODE_ENV=development
EXPOSE 5173

# Vite est lancé directement avec Node ; npm et son cache ne restent pas dans l'image.
CMD ["node", "node_modules/vite/bin/vite.js", "--host", "0.0.0.0"]
