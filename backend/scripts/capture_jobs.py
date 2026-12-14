from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.domains.capture.processing import Processor
    from app.domains.knowledge.embeddings import EmbeddingProvider
    from app.domains.notifications.delivery import PushSender
    from app.domains.privacy.processing import GoogleCredentialRevoker
    from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.jobs")
HEARTBEAT = Path("/tmp/miveralta-capture-jobs.heartbeat")  # noqa: S108


async def _loop(
    database: Database,
    mode: str,
    processor: Processor | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    embedding_model: str | None = None,
    push_sender: PushSender | None = None,
    privacy_settings: Settings | None = None,
    privacy_google_provider: GoogleCredentialRevoker | None = None,
) -> None:
    if mode == "worker":
        from app.domains.capture.processing import intake
        from app.domains.capture.processing import process_once as process_capture_once
        from app.domains.notifications.delivery import process_delivery_once
        from app.domains.privacy.processing import process_once as process_privacy_once
        from app.domains.privacy.processing import process_retention_once

        if embedding_provider is not None and embedding_model is not None:
            from app.domains.knowledge.embeddings import (
                process_once as process_embedding_once,
            )
            from app.domains.knowledge.embeddings import (
                schedule_index_once,
            )
    else:
        from app.domains.capture.processing import schedule_once
        from app.domains.notifications.delivery import schedule_due_reminders
        from app.domains.privacy.processing import schedule_retention_once

    while True:
        try:
            if mode == "worker":
                count = int(
                    await process_capture_once(
                        database,
                        processor if processor is not None else intake,
                        timeout_seconds=45,
                        lease_seconds=60,
                    )
                )
            else:
                count = await schedule_once(database)
            if mode == "scheduler":
                async with database.sessionmaker.begin() as db:
                    count += await schedule_due_reminders(db)
                    if privacy_settings is not None:
                        await schedule_retention_once(db)
            if mode == "worker" and embedding_provider is not None and embedding_model is not None:
                async with database.sessionmaker.begin() as db:
                    count += await schedule_index_once(db, embedding_model)
                count += int(
                    await process_embedding_once(database, embedding_provider, embedding_model)
                )
            if mode == "worker":
                count += int(await process_delivery_once(database, push_sender))
                if privacy_settings is not None:
                    count += int(
                        await process_privacy_once(
                            database, privacy_settings, privacy_google_provider
                        )
                    )
                    count += int(await process_retention_once(database, privacy_settings))
            await asyncio.to_thread(HEARTBEAT.touch, mode=0o600)
        except Exception as exc:
            logger.error(
                "job loop iteration failed",
                extra={"fields": {"mode": mode, "error_type": type(exc).__name__}},
            )
            await asyncio.sleep(5)
        else:
            await asyncio.sleep(0.1 if count else (1 if mode == "worker" else 5))


async def _worker(database: Database, settings: Settings) -> None:
    import httpx

    from app.domains.capture.assistant import Assistant
    from app.domains.capture.local_rules import process_local_command
    from app.domains.capture.processing import intake
    from app.domains.google.client import GoogleClient
    from app.domains.notifications.delivery import FcmPushSender
    from app.infrastructure.openai_capture import OpenAICapture, OpenAIEmbedding

    google_http = httpx.AsyncClient(timeout=10, trust_env=False)
    google_secret = (
        settings.google_oauth_client_secret.get_secret_value()
        if settings.google_oauth_client_secret
        else ""
    )
    google_provider = GoogleClient(
        google_http, settings.google_oauth_client_id or "", google_secret
    )
    has_external_worker = (
        settings.ai_enabled or settings.embeddings_enabled or settings.fcm_project_id is not None
    )
    processor: Processor = process_local_command if settings.local_rules_enabled else intake
    try:
        if not has_external_worker:
            await _loop(
                database,
                "worker",
                processor=processor,
                privacy_settings=settings,
                privacy_google_provider=google_provider,
            )
            return
        embedding_provider = None
        push_sender = None
        key = settings.openai_api_key
        if settings.ai_enabled:
            assert key
            extraction = settings.openai_extraction_model
            transcription = settings.openai_transcription_model
            assert extraction and transcription
        else:
            extraction = transcription = None
        if settings.embeddings_enabled:
            embedding_model = settings.openai_embedding_model
            assert embedding_model
        else:
            embedding_model = None
        async with httpx.AsyncClient(
            base_url="https://api.openai.com/v1/",
            timeout=35,
            trust_env=False,
        ) as client:
            if settings.embeddings_enabled:
                assert embedding_model
                assert key
                embedding_provider = OpenAIEmbedding(
                    client, key.get_secret_value(), embedding_model
                )
            if settings.ai_enabled:
                assert extraction and transcription
                assert key
                adapter = OpenAICapture(client, key.get_secret_value(), extraction, transcription)
                processor = Assistant(
                    adapter,
                    settings.attachment_dir,
                    extraction_model=extraction,
                    transcription_model=transcription,
                )
            fcm_project_id = settings.fcm_project_id
            fcm_access_token = settings.fcm_access_token
            if fcm_project_id is not None and fcm_access_token is not None:
                push_sender = FcmPushSender(
                    client,
                    fcm_project_id,
                    fcm_access_token.get_secret_value(),
                )
            await _loop(
                database,
                "worker",
                processor,
                embedding_provider,
                embedding_model,
                push_sender,
                settings,
                google_provider,
            )
    finally:
        await google_http.aclose()


async def _run(args: argparse.Namespace) -> None:
    from app.core.config import get_settings
    from app.core.logging import configure_logging
    from app.infrastructure.db import Database

    settings = get_settings()
    configure_logging(settings.log_level)
    database = Database(settings.database_url)
    try:
        if args.mode == "worker":
            await _worker(database, settings)
            return
        if args.mode == "scheduler":
            await _loop(database, args.mode, privacy_settings=settings)
            return
        async with database.sessionmaker() as db:
            if args.mode == "dead":
                from sqlalchemy import select

                from app.domains.jobs.models import Job

                rows = await db.execute(
                    select(Job.id, Job.job_type, Job.attempts, Job.last_error, Job.completed_at)
                    .where(Job.status == "failed")
                    .order_by(Job.completed_at.desc(), Job.id)
                    .limit(args.limit)
                )
                print(json.dumps([dict(row._mapping) for row in rows], default=str))
            else:
                from app.domains.capture.service import reprocess
                from app.domains.identity.content_access import ContentAccess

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
