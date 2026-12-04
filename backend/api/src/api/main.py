import uvicorn

from api.config import settings


def main() -> None:
    uvicorn.run(
        "api.api:app",
        host=settings.host,
        port=settings.port,
    )


if __name__ == "__main__":
    main()
