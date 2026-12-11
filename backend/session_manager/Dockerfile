FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY contracts /app/contracts
COPY session_manager/pyproject.toml session_manager/uv.lock /app/session_manager/
COPY session_manager/src /app/session_manager/src

WORKDIR /app/session_manager
RUN uv sync --frozen --no-dev

CMD ["uv", "run", "--no-sync", "python", "-m", "session_manager.main"]