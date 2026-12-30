# A small runtime image, built from the same lockfile CI uses.
FROM ghcr.io/astral-sh/uv:0.14 AS uv

FROM python:3.12-slim AS build

COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/fieldmark-venv

WORKDIR /build
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/fieldmark-venv/bin:$PATH" \
    FIELDMARK_DB=/data/fieldmark.db

COPY --from=build /opt/fieldmark-venv /opt/fieldmark-venv
RUN useradd --create-home --uid 10001 fieldmark \
    && install -d -o fieldmark -g fieldmark /data

USER fieldmark
WORKDIR /home/fieldmark
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["fieldmark", "healthcheck"]

ENTRYPOINT ["fieldmark"]
CMD ["--help"]
