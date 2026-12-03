FROM node:26.14.0-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389

WORKDIR /app
RUN mkdir -p /app/dist && chown -R node:node /app
USER node

COPY --chown=node:node package.json ./
RUN npm install --no-audit --no-fund

COPY --chown=node:node . .

ENV NODE_ENV=development
EXPOSE 5173

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
