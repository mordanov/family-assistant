"""Recovery: `python -m scripts.reset_admin_password` applies the configured admin password."""

import asyncio

from app.core.config import get_settings
from app.domains.identity.bootstrap import reset_admin_password
from app.infrastructure.db import Database


async def main() -> None:
    settings = get_settings()
    db = Database(settings.database_url)
    async with db.sessionmaker() as session:
        await reset_admin_password(session, settings)
    await db.dispose()
    print("administrator password reset; existing admin sessions were signed out")


if __name__ == "__main__":
    asyncio.run(main())
