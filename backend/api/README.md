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