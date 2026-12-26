ARG NPM_CACHE_SOURCE=online-cache
ARG CLI_BUILD=tools-online
ARG RENDER_BUILD=render-online
FROM scratch AS online-cache
COPY package.json /use-registry

FROM ${NPM_CACHE_SOURCE} AS npm-cache

FROM node:24.15.0-trixie-slim@sha256:291be77873bc04731968cacf82f0fcef17cee8cf200c6b6951e2bcab41560eb7 AS node
ENV npm_config_audit=false npm_config_fund=false

FROM node AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN --mount=type=cache,target=/root/.npm --mount=type=bind,from=npm-cache,target=/seed,rw \
    if test -f /seed/use-registry; then npm ci --prefer-offline --maxsockets=6; \
    else npm ci --offline --cache /seed/frontend; fi
COPY frontend/ ./
RUN npm run build

FROM node AS tools-base
WORKDIR /opt/studio-cli
COPY deploy/cli/package*.json ./

FROM tools-base AS tools-online
RUN --mount=type=cache,target=/root/.npm npm ci --omit=dev \
    && node_modules/.bin/pi --version && node_modules/.bin/codex --version

FROM tools-base AS tools-offline
RUN --mount=type=bind,from=npm-cache,target=/seed,rw npm ci --omit=dev --offline --cache /seed/cli \
    && node_modules/.bin/pi --version && node_modules/.bin/codex --version

FROM ${CLI_BUILD} AS tools
RUN --mount=type=bind,source=deploy/cli/pi-ws-only.mjs,target=/tmp/pi-ws-only.mjs \
    chunk=/opt/studio-cli/node_modules/@earendil-works/pi-coding-agent/dist/bundle/chunks/openai-codex-responses-QDGDHVR3.js \
    && node /tmp/pi-ws-only.mjs "$chunk" "$chunk.ws.js" \
    && node --check "$chunk.ws.js" \
    && mv "$chunk.ws.js" "$chunk"

FROM golang:1.24.8-bookworm@sha256:4ed690d6649d63c312b99a6120025ec79ce3b542968a37da53d6236c7c61a848 AS object-builder
COPY scripts/build-minio.sh /tmp/build-minio.sh
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    sh /tmp/build-minio.sh /out

FROM python:3.13.14-slim-trixie@sha256:9662417aace5ae7b8e2609cce472b72a8958e134ba372808abe9cc1a0c0125e6 AS linux
ENV LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/studio
RUN groupadd -g 10001 studio && useradd --no-log-init -u 10001 -g studio -m studio

FROM linux AS minio-runtime
COPY deploy/minio-entrypoint.sh /opt/minio/
RUN install -d -o studio -g studio -m 700 /objects
USER studio
ENTRYPOINT ["sh", "/opt/minio/minio-entrypoint.sh"]

FROM minio-runtime AS minio
COPY --from=object-builder /out/ /opt/minio/

FROM minio-runtime AS minio-prebuilt
COPY --from=minio-artifact /minio /LICENSE /opt/minio/
ARG MINIO_SHA256
RUN echo "${MINIO_SHA256:?supply trusted producer SHA256}  /opt/minio/minio" | sha256sum -c - \
    && /opt/minio/minio --version | grep -F "RELEASE.2025-10-15T17-29-55Z"

FROM linux AS python-deps
# Keep the Python prefix separate: the author sandbox selectively binds sys.base_prefix.
RUN cp -a /usr/local /opt/python && pip install --no-cache-dir uv==0.11.28
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project --python /opt/python/bin/python3.13 \
    && .venv/bin/python -c "import sys; assert sys.base_prefix == '/opt/python'"

FROM linux AS base
WORKDIR /app
COPY --from=python-deps /opt/python /opt/python
COPY --from=python-deps /app/.venv .venv
ENV PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin PI_STUDIO_DATA=/app/data
RUN install -d -m 700 -o studio -g studio /app/data /objects

FROM scratch AS code
WORKDIR /app
COPY main.py alembic.ini ./
COPY creation/ creation/
COPY workbench/ workbench/
COPY migrations/ migrations/
COPY pi_runtime/ pi_runtime/

FROM base AS web
COPY --from=code /app/ /app/
COPY --from=ui /ui/dist frontend/dist
COPY deploy/storage-init.py /opt/deploy/
USER studio
CMD ["uvicorn", "main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]

FROM python-deps AS reference-deps
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group references --no-install-project --python /opt/python/bin/python3.13
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_PROJECT_ENVIRONMENT=/opt/author uv sync --locked --only-group author --no-install-project --python /opt/python/bin/python3.13

FROM base AS render-base
RUN apt-get update && apt-get install -y --no-install-recommends \
    bubblewrap unzip curl ca-certificates util-linux fontconfig fonts-dejavu-core=2.37-8 \
    libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libcairo2 libcups2t64 libdbus-1-3 \
    libexpat1 libgbm1 libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libudev1 \
    libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /opt/node/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /opt/node/lib/node_modules/npm
RUN ln /opt/node/bin/node /usr/bin/node \
    && ln -s ../lib/node_modules/npm/bin/npm-cli.js /opt/node/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /opt/node/bin/npx
ENV PATH=/app/.venv/bin:/opt/studio-cli/node_modules/.bin:/opt/node/bin:/usr/local/bin:/usr/bin:/bin
COPY package*.json ./
COPY renderer/package.json renderer/

FROM render-base AS render-online
RUN --mount=type=cache,target=/root/.npm,sharing=locked \
    npm --cache /root/.npm ci --omit=dev --no-audit --no-fund

FROM render-base AS render-offline
RUN --mount=type=bind,from=npm-cache,target=/seed,rw npm ci --omit=dev --offline \
    --cache /seed/render --no-audit --no-fund

FROM ${RENDER_BUILD} AS worker
COPY renderer/ renderer/
ARG BROWSER_TIMING=standard
RUN python renderer/configure-emulated-browser.py "$BROWSER_TIMING"
RUN apt-get update && npm run setup-renderer && rm -rf /var/lib/apt/lists/* .runtime/*.deb \
    && chrome="$(node -p "require('./.runtime/browser.json').relativePath")" \
    && "$chrome" --version && chmod 0755 node_modules/@ffprobe-installer/linux-x64/ffprobe
COPY --from=tools /opt/studio-cli /opt/studio-cli
RUN apt-get update && apt-get install -y --no-install-recommends file && rm -rf /var/lib/apt/lists/*
COPY --from=reference-deps /opt/author /opt/author
COPY --from=reference-deps /app/.venv /app/.venv
# Visual references are assets; editorial skill bundles are not author inputs.
COPY content_skills/references/ content_skills/references/
COPY content_skills/advertising-creative-ru/ content_skills/advertising-creative-ru/
COPY content_skills/design-adaptations/ content_skills/design-adaptations/
RUN rm -r node_modules/hyperframes/dist/skills/media-use
COPY brand_assets/ brand_assets/
COPY .pi/ .pi/
COPY deploy/render-smoke/ /opt/deploy/render-smoke/
COPY deploy/worker-ready.py /opt/deploy/
RUN install -d -o studio -g studio -m 700 /home/studio/.pi/agent /home/studio/.codex
COPY --from=code /app/ /app/
USER studio
RUN node_modules/@ffprobe-installer/linux-x64/ffprobe -version >/dev/null
CMD ["python", "-m", "workbench.worker"]
