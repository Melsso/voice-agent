FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY contracts /app/contracts
COPY orchestrator/pyproject.toml orchestrator/uv.lock /app/orchestrator/
COPY orchestrator/src /app/orchestrator/src

WORKDIR /app/orchestrator
RUN uv sync --frozen --no-dev

CMD ["uv", "run", "--no-sync", "python", "-m", "orchestrator.main"]