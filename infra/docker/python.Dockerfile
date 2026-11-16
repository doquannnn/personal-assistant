# syntax=docker/dockerfile:1
# Python + uv cho code của repo. Build context = gốc repo. Phiên bản lấy từ versions.env (qua ./dc).
#   target base   chỉ có dependency đã khoá (uv.lock) — nền cho llm-proxy / llm-warmup
#   target runtime  + infra/llm-proxy.py, llm-warmup.py, pa-watch.py — image của llm-proxy, llm-warmup, watch
#   target research  + gói của mcp_servers/research (mcp, trafilatura) và code của nó — image của service research
#   target google  + gói của mcp_servers/google (mcp) và code của nó — image của service google (Gmail + Calendar)
#   target tools  thêm git; repo được bind mount vào /work — chạy uv add, docs-index/build.py, bench
ARG PYTHON_VERSION
ARG UV_VERSION
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim AS base
# Chạy bằng uid của người dùng trên máy: file ghi ra bind mount (uv.lock…) không thành của root.
ARG PA_UID=1000
ARG PA_GID=1000
COPY --from=uv /uv /uvx /bin/
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_CACHE_DIR=/tmp/uv-cache \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH
RUN groupadd -o -g "$PA_GID" dev && useradd -o -m -u "$PA_UID" -g "$PA_GID" dev \
    && mkdir -p /opt/venv /app /work && chown dev:dev /opt/venv /app /work
USER dev
WORKDIR /app
COPY --chown=dev:dev pyproject.toml uv.lock .python-version ./
# Thành viên workspace: uv cần pyproject của chúng để đối chiếu uv.lock (--locked).
COPY --chown=dev:dev mcp_servers/research/pyproject.toml mcp_servers/research/
COPY --chown=dev:dev mcp_servers/google/pyproject.toml mcp_servers/google/
RUN --mount=type=cache,target=/tmp/uv-cache,uid=${PA_UID},gid=${PA_GID} \
    uv sync --locked --no-dev

FROM base AS tools
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
USER dev
WORKDIR /work

# MCP server tra cứu web: thêm gói của riêng nó lên trên base.
FROM base AS research
RUN --mount=type=cache,target=/tmp/uv-cache,uid=${PA_UID},gid=${PA_GID} \
    uv sync --locked --no-dev --package research
COPY --chown=dev:dev mcp_servers/research/*.py /app/mcp_servers/research/
CMD ["python", "-u", "/app/mcp_servers/research/server.py"]

# MCP server Gmail + Google Calendar.
FROM base AS google
RUN --mount=type=cache,target=/tmp/uv-cache,uid=${PA_UID},gid=${PA_GID} \
    uv sync --locked --no-dev --package google
COPY --chown=dev:dev mcp_servers/google/*.py /app/mcp_servers/google/
CMD ["python", "-u", "/app/mcp_servers/google/server.py"]

# Khai báo sau cùng nhưng không dựa vào tools: `--target runtime` chỉ build base + lớp này.
FROM base AS runtime
COPY --chown=dev:dev infra/llm-proxy.py infra/llm-warmup.py infra/pa-watch.py /app/infra/
CMD ["python", "-u", "/app/infra/llm-proxy.py"]
