FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --user-group appuser \
    && mkdir /models \
    && chown appuser:appuser /models

COPY contracts /app/contracts
COPY voice/pyproject.toml voice/uv.lock /app/voice/
COPY voice/src /app/voice/src

WORKDIR /app/voice
RUN uv sync --frozen --no-dev

USER appuser

HEALTHCHECK --interval=5s --timeout=3s --retries=120 --start-period=10s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"VOICE_PORT\"]}/health', timeout=2)"]

CMD ["uv", "run", "--no-sync", "python", "-m", "voice.main"]