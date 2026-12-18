# Two stages: the build stage has compilers and Poetry; the final image has
# only Python, the installed packages and the code (about a quarter the size).

# ---- Build: install the production dependencies into /app/.venv ----------
FROM python:3.11-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && pip install "poetry>=2,<3"

WORKDIR /app
COPY pyproject.toml poetry.lock ./
# --only main: no formatters, type checker or test tools in production.
RUN poetry install --no-root --only main \
    && rm -rf .venv/lib/python3.11/site-packages/pip* .venv/lib/python3.11/site-packages/setuptools* \
    && python -m compileall -q -j 0 .venv/lib

# ---- Runtime ---------------------------------------------------------------
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH

# curl: the compose healthcheck calls /health/ with it.
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY api ./api
# Compiled ahead: the app user cannot write bytecode at runtime, and compiling
# Django, pandas and boto on the first request took over 10 seconds.
RUN python -m compileall -q -j 0 api
COPY docker/entrypoint.sh /usr/local/bin/entrypoint
RUN chmod 0755 /usr/local/bin/entrypoint \
    && mkdir -p /app/static /app/media \
    && chown app:app /app/static /app/media

EXPOSE 8000
# Starts as root only to fix volume ownership, then runs everything as `app`.
CMD ["entrypoint"]
