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

EXPOSE 8200

CMD ["uv", "run", "--no-sync", "python", "-m", "voice.main"]