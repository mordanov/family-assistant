import argparse
import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.domains.capture.processing import process_once, schedule_once
from app.domains.capture.service import reprocess
from app.domains.identity.content_access import ContentAccess
from app.domains.jobs.models import Job
from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.jobs")
HEARTBEAT = Path("/tmp/miveralta-capture-jobs.heartbeat")  # noqa: S108


async def _loop(database: Database, mode: str) -> None:
    step: Callable[[Database], Awaitable[int | bool]] = (
        process_once if mode == "worker" else schedule_once
    )
    while True:
        try:
            count = await step(database)
            await asyncio.to_thread(HEARTBEAT.touch, mode=0o600)
        except Exception as exc:
            logger.error(
                "job loop iteration failed",
                extra={"fields": {"mode": mode, "error_type": type(exc).__name__}},
            )
            await asyncio.sleep(5)
        else:
            await asyncio.sleep(0.1 if count else (1 if mode == "worker" else 5))


async def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    database = Database(settings.database_url)
    try:
        if args.mode in ("worker", "scheduler"):
            await _loop(database, args.mode)
            return
        async with database.sessionmaker() as db:
            if args.mode == "dead":
                rows = await db.execute(
                    select(Job.id, Job.job_type, Job.attempts, Job.last_error, Job.completed_at)
                    .where(Job.status == "failed")
                    .order_by(Job.completed_at.desc(), Job.id)
                    .limit(args.limit)
                )
                print(json.dumps([dict(row._mapping) for row in rows], default=str))
            else:
                await reprocess(
                    db,
                    ContentAccess(args.family_id, args.member_id),
                    args.capture_id,
                    args.idempotency_key,
                    version=args.version,
                )
                await db.commit()
                print("Processing run queued")
    finally:
        await database.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run and inspect Assistant capture jobs")
    commands = parser.add_subparsers(dest="mode", required=True)
    for mode in ("worker", "scheduler", "health"):
        commands.add_parser(mode)
    dead = commands.add_parser("dead")
    dead.add_argument("--limit", type=int, default=25, choices=range(1, 101), metavar="1..100")
    rerun = commands.add_parser("reprocess")
    rerun.add_argument("--family-id", type=UUID, required=True)
    rerun.add_argument("--member-id", type=UUID, required=True)
    rerun.add_argument("--capture-id", type=UUID, required=True)
    rerun.add_argument("--idempotency-key", type=UUID, required=True)
    rerun.add_argument("--version", required=True)
    args = parser.parse_args()
    if args.mode == "health":
        healthy = HEARTBEAT.exists() and time.time() - HEARTBEAT.stat().st_mtime < 60
        raise SystemExit(0 if healthy else 1)
    if args.mode == "reprocess" and not 1 <= len(args.version) <= 64:
        parser.error("processing version must be 1 to 64 characters")
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
