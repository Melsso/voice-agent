import logging

import uvicorn

from voice.config import settings


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    uvicorn.run("voice.app:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()