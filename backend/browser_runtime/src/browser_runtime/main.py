import asyncio
import logging

from browser_runtime.connection import BrowserConnection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


async def main() -> None:
    connection = BrowserConnection()

    try:
        browser = await connection.connect()

        if not browser.contexts:
            raise RuntimeError("Connected Chromium has no browser context")

        context = browser.contexts[0]
        pages = context.pages

        if not pages:
            raise RuntimeError("Connected Chromium has no existing pages")

        page = pages[0]

        logger.info("Attached to existing tab: %s", page.url)

        await page.goto(
            "https://www.google.com",
            wait_until="domcontentloaded",
        )

        logger.info("Navigation completed: %s", page.url)

    except Exception:
        logger.exception("Browser runtime smoke test failed")
        raise

    finally:
        await connection.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
