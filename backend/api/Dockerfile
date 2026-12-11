FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY contracts /app/contracts
COPY api/pyproject.toml api/uv.lock api/README.md /app/api/
COPY api/src /app/api/src

WORKDIR /app/api
RUN uv sync --frozen --no-dev

HEALTHCHECK --interval=5s --timeout=3s --retries=5 --start-period=10s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"API_PORT\"]}/health', timeout=2)"]

CMD ["uv", "run", "--no-sync", "python", "-m", "api.main"]