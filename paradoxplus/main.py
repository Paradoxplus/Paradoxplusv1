"""Safe entry point for the staged Python migration."""
from __future__ import annotations

import asyncio
import logging
from dotenv import load_dotenv

from .config import Settings
from .bot import ParadoxPlusBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def main() -> None:
    load_dotenv()
    settings = Settings.from_env()
    if not settings.migration_enabled:
        raise RuntimeError(
            "Python migration is not production-enabled. Set PYTHON_MIGRATION_ENABLE=true only "
            "after command, dashboard, persistence, and failover parity tests pass."
        )
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is required; refusing to start without shared PostgreSQL")
    bot = ParadoxPlusBot()
    async with bot:
        await bot.start(settings.discord_token)


if __name__ == "__main__":
    asyncio.run(main())
