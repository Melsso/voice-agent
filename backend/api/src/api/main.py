import uvicorn

from api.config import settings


def main() -> None:
    uvicorn.run(
        "api.api:app",
        host=settings.host,
        port=settings.port,
        ws_ping_interval=settings.ws_ping_interval,
        ws_ping_timeout=settings.ws_ping_timeout,
    )


if __name__ == "__main__":
    main()