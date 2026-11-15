# syntax=docker/dockerfile:1
# Bench only: the pinned Hermes image + uv, to add a dependency into a plugin's own venv
# (Hermes keeps it in $HERMES_HOME/installs/*/environments/*/venv; see setup-homes.sh).
ARG HERMES_VERSION
ARG UV_VERSION
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv
FROM nousresearch/hermes-agent:${HERMES_VERSION}
COPY --from=uv /uv /usr/local/bin/uv
