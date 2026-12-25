FROM node:22-slim AS frontend-builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY next.config.mjs postcss.config.mjs tsconfig.json ./
COPY src ./src
RUN npm run build && npm prune --omit=dev

FROM python:3.12-slim AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV PORT=3000
ENV BACKEND_PORT=8000
ENV BACKEND_URL=http://127.0.0.1:8000
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates nodejs npm && rm -rf /var/lib/apt/lists/*
COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=frontend-builder /app/package.json ./package.json
COPY --from=frontend-builder /app/node_modules ./node_modules
COPY --from=frontend-builder /app/.next ./.next
COPY --from=frontend-builder /app/next.config.mjs ./next.config.mjs
COPY --from=frontend-builder /app/src ./src

COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY backend ./backend
COPY data ./data
COPY pack ./pack
COPY scripts ./scripts
RUN chmod +x /app/scripts/*.sh && mkdir -p /app/db
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 CMD curl -sf "http://127.0.0.1:${PORT:-3000}/api/health" || exit 1
CMD ["bash", "scripts/start.sh"]
