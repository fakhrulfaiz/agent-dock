# agent-dock for a server. How to use it: docs/docker.md
# It has no keys and no agents in it. `plain`, the usual one, has no Node; `node` has it, for coding agents and agents in JavaScript.

FROM ghcr.io/astral-sh/uv:0.12.15 AS uv

FROM python:3.12.16-slim-trixie AS plain
COPY --from=uv /uv /usr/local/bin/uv

# tini ends processes that lost their parent. Packages from Git need git.
RUN apt-get update && apt-get install -y --no-install-recommends tini git && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=automatic PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY src src
RUN uv sync --locked --no-dev --no-editable --no-cache

# Everything that has to survive an update is under /data. The agents are in /agents.
RUN useradd --uid 1000 --create-home --home-dir /data/home dock && mkdir -p /agents /data/state && chown -R dock:dock /agents /data
ENV HOME=/data/home \
    DOCK_HOST=0.0.0.0 \
    DOCK_AGENTS_DIR=/agents DOCK_STATE_DIR=/data/state DOCK_PACKAGES_DIR=/data/packages \
    UV_CACHE_DIR=/data/uv UV_PYTHON_INSTALL_DIR=/data/python \
    PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin
USER dock
WORKDIR /data
VOLUME /data
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('DOCK_PORT') or os.environ.get('PORT') or 8790}/healthz\", timeout=4)"]
ENTRYPOINT ["tini", "--", "dock"]
CMD ["serve"]

FROM node:26.15.1-trixie-slim AS node-program

FROM plain AS node
USER root
COPY --from=node-program /usr/local/bin/node /usr/local/bin/node
COPY --from=node-program /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/* \
  && ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
USER dock

# What `docker build .` makes when no part is named.
FROM plain
