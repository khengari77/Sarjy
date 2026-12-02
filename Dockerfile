# The web app's image: the SvelteKit server plus a private copy of the API on 127.0.0.1 (see web-api-entrypoint.sh).
FROM node:22-slim AS web
WORKDIR /app/apps/web
RUN npm install -g pnpm@10.32.1
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web ./
COPY packages/contracts /app/packages/contracts
RUN pnpm build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.11 /uv /usr/local/bin/uv
# Node's runtime is one binary; it needs only libstdc++, which the slim Debian base already carries for apt.
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY apps/api ./apps/api
COPY migrations ./migrations
COPY alembic.ini ./
COPY --from=web /app/apps/web/build ./build
COPY --from=web /app/apps/web/node_modules ./node_modules
COPY --from=web /app/apps/web/package.json ./
COPY apps/web/server.js ./server.js
COPY infra/web-api-entrypoint.sh ./entrypoint.sh
ENV PATH=/app/.venv/bin:$PATH NODE_ENV=production HOST=0.0.0.0 PORT=3000
EXPOSE 3000
CMD ["bash", "./entrypoint.sh"]
