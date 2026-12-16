# Agent image. Battle play still needs a Showdown server (see compose.yaml).
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /uvx /bin/
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl build-essential pkg-config git \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
COPY scripts/build-engine.sh scripts/build-engine.sh
RUN uv sync --frozen --no-dev
ENV VIRTUAL_ENV=/app/.venv
ENV PATH="/app/.venv/bin:/root/.cargo/bin:${PATH}"
RUN bash scripts/build-engine.sh
ENTRYPOINT ["geonbubot"]
CMD ["--help"]
