FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY contracts /app/contracts
COPY api/pyproject.toml api/uv.lock api/README.md /app/api/
COPY api/src /app/api/src

WORKDIR /app/api
RUN uv sync --frozen --no-dev

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "python", "-m", "api.main"]