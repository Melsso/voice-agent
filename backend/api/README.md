# API

FastAPI gateway for the browser agent application.

## Development

Install dependencies:

    uv sync

Run the API:

    uv run api

The default address is http://localhost:8000.

## Endpoints

- GET /health
- GET /health/live
- WS /ws - the browser's single connection. Down: the most recent orchestrator
  events (replayed on connect), then live events from Redis, voice messages and
  TTS audio. Up: `start_run`, `cancel_run`, `pause_run`, `resume_run`, voice
  control messages (`ptt_start`, `ptt_end`, `playback_stop`, `speak`) and
  microphone audio as binary PCM16 frames.
- /browser/{path} - HTTP proxy to the browser's noVNC service
- WS /browser/websockify - VNC WebSocket. The API authenticates to the VNC
  server itself, so the frontend never sees the VNC password.
- WS /browser/{path} - generic WebSocket proxy to the browser service

## Configuration

Settings can be provided through environment variables prefixed with `API_`.

- `API_VNC_PASSWORD` (required): must match `VNC_PASSWORD` in `infrastructure/browser/.env`
- `API_HOST`
- `API_PORT`
- `API_BROWSER_HTTP_URL`
- `API_PROXY_TIMEOUT`
- `API_REDIS_URL`
- `API_VOICE_WS_URL`
- `API_SESSION_ID`
- `API_REPLAY_COUNT`: events replayed to a newly connected browser (default 300)