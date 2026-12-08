"""Private attachment storage and upload request limits."""

import codecs
import os
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO, cast
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1.schemas.assistant import Attachment, AttachmentKind
from app.core.errors import ApiError, ErrorCode, error_body
from app.core.ids import uuid7
from app.domains.capture.attachment_models import UPLOAD_KEY_CONSTRAINT, AttachmentRow
from app.domains.identity.content_access import ContentAccess
from app.domains.identity.models import Family, User

_CHUNK_BYTES = 64 * 1024
_MULTIPART_OVERHEAD_BYTES = 64 * 1024
_TOO_LARGE = "Attachment exceeds the upload size limit"
_MEDIA_TYPES: dict[AttachmentKind, frozenset[str]] = {
    "audio": frozenset({"audio/mp4"}),
    "image": frozenset({"image/jpeg", "image/png", "image/webp"}),
    "file": frozenset({"application/pdf", "text/plain"}),
}
_SIGNATURES = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "application/pdf": b"%PDF-",
}


def attachment_path(root: Path, id: UUID) -> Path:
    return root / str(id)


def attachment_view(row: AttachmentRow) -> Attachment:
    return Attachment(
        id=row.id,
        kind=cast(AttachmentKind, row.kind),
        media_type=row.media_type,
        size_bytes=row.size_bytes,
        duration_ms=row.duration_ms,
        created_at=row.created_at,
    )


def _declared_type(kind: AttachmentKind, file: UploadFile) -> str:
    media_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if media_type in {"audio/m4a", "audio/x-m4a"}:
        media_type = "audio/mp4"
    if media_type not in _MEDIA_TYPES.get(kind, ()):
        raise ApiError(415, ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Unsupported attachment media type")
    return media_type


def _matches_signature(media_type: str, head: bytes) -> bool:
    if media_type == "audio/mp4":
        return len(head) >= 16 and head[4:8] == b"ftyp" and int.from_bytes(head[:4]) >= 16
    if media_type == "image/webp":
        return head.startswith(b"RIFF") and head[8:12] == b"WEBP"
    return head.startswith(_SIGNATURES[media_type])


def _invalid_contents() -> ApiError:
    return ApiError(
        415, ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Attachment does not match its media type"
    )


def _private_open(path: Path) -> BinaryIO:
    return open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600))


async def _write_file(
    target: BinaryIO, file: UploadFile, media_type: str, kind: AttachmentKind, max_bytes: int
) -> tuple[int, str]:
    digest = sha256(f"{kind}\0{media_type}\0".encode())
    decoder = codecs.getincrementaldecoder("utf-8")() if media_type == "text/plain" else None
    size = 0
    while chunk := await file.read(min(_CHUNK_BYTES, max_bytes - size + 1)):
        if size + len(chunk) > max_bytes:
            raise ApiError(413, ErrorCode.PAYLOAD_TOO_LARGE, _TOO_LARGE)
        if decoder is not None:
            try:
                if "\0" in decoder.decode(chunk):
                    raise _invalid_contents()
            except UnicodeDecodeError as exc:
                raise _invalid_contents() from exc
        elif size == 0 and not _matches_signature(media_type, chunk):
            raise _invalid_contents()
        size += len(chunk)
        digest.update(chunk)
        await run_in_threadpool(target.write, chunk)
    if not size:
        raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Attachment must not be empty")
    if decoder is not None:
        try:
            decoder.decode(b"", final=True)
        except UnicodeDecodeError as exc:
            raise _invalid_contents() from exc
    return size, digest.hexdigest()


async def upload(
    db: AsyncSession,
    access: ContentAccess,
    root: Path,
    max_bytes: int,
    user_budget_bytes: int,
    family_budget_bytes: int,
    key: UUID,
    kind: AttachmentKind,
    file: UploadFile,
) -> AttachmentRow:
    """Store one upload; commits a new attachment on a session with no pending caller writes."""
    media_type = _declared_type(kind, file)
    attachment_id = uuid7()
    await run_in_threadpool(root.mkdir, parents=True, mode=0o700, exist_ok=True)
    path = attachment_path(root, attachment_id)
    target = _private_open(path)
    commit_started = False
    try:
        with target:
            size, request_hash = await _write_file(target, file, media_type, kind, max_bytes)
            await run_in_threadpool(target.flush)
            await run_in_threadpool(os.fsync, target.fileno())
        statement = (
            insert(AttachmentRow)
            .values(
                id=attachment_id,
                family_id=access.family_id,
                created_by=access.member_id,
                kind=kind,
                media_type=media_type,
                size_bytes=size,
                idempotency_key=key,
                request_hash=request_hash,
            )
            .on_conflict_do_nothing(constraint=UPLOAD_KEY_CONSTRAINT)
            .returning(AttachmentRow)
        )
        try:
            await db.scalar(
                select(Family.id).where(Family.id == access.family_id).with_for_update()
            )
            await db.scalar(
                select(User.id)
                .where(
                    User.id == access.member_id,
                    User.family_id == access.family_id,
                    User.status == "active",
                )
                .with_for_update()
            )
            row = (await db.scalars(statement)).one_or_none()
            if row is not None:
                user_used = int(
                    (
                        await db.scalar(
                            select(func.coalesce(func.sum(AttachmentRow.size_bytes), 0)).where(
                                AttachmentRow.family_id == access.family_id,
                                AttachmentRow.created_by == access.member_id,
                            )
                        )
                    )
                    or 0
                )
                family_used = int(
                    (
                        await db.scalar(
                            select(func.coalesce(func.sum(AttachmentRow.size_bytes), 0)).where(
                                AttachmentRow.family_id == access.family_id
                            )
                        )
                    )
                    or 0
                )
                if user_used > user_budget_bytes or family_used > family_budget_bytes:
                    raise ApiError(
                        413,
                        ErrorCode.PAYLOAD_TOO_LARGE,
                        "Attachment storage budget exceeded",
                    )
                # The returned metadata must stay readable with expire_on_commit sessions.
                db.expunge(row)
                # A lost commit acknowledgement may leave a row referencing this file.
                commit_started = True
                try:
                    await db.commit()
                except IntegrityError:
                    commit_started = False
                    raise
                return row
            row = (
                await db.scalars(
                    select(AttachmentRow).where(
                        AttachmentRow.family_id == access.family_id,
                        AttachmentRow.created_by == access.member_id,
                        AttachmentRow.idempotency_key == key,
                    )
                )
            ).one()
            if row.request_hash != request_hash:
                raise ApiError(
                    409,
                    ErrorCode.IDEMPOTENCY_KEY_REUSED,
                    "Idempotency-Key was used with another body",
                )
            try:
                await run_in_threadpool(os.link, path, attachment_path(root, row.id))
            except FileExistsError:
                pass
            return row
        except BaseException:
            await db.rollback()
            raise
    finally:
        if not commit_started:
            await run_in_threadpool(path.unlink, missing_ok=True)


class _BodyTooLarge(MultiPartException):
    pass


class UploadLimitMiddleware:
    """Stop the attachment route's body stream before oversized chunks reach the parser."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.body_limit = max_bytes + _MULTIPART_OVERHEAD_BYTES

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] != "/api/v1/attachments"
        ):
            await self.app(scope, receive, send)
            return

        def rejection() -> JSONResponse:
            return JSONResponse(
                error_body(ErrorCode.PAYLOAD_TOO_LARGE, _TOO_LARGE), status_code=413
            )

        try:
            content_length = int(Headers(scope=scope).get("content-length", ""))
        except ValueError:
            content_length = 0
        if content_length > self.body_limit:
            await rejection()(scope, receive, send)
            return

        received = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.body_limit:
                    exceeded = True
                    raise _BodyTooLarge(_TOO_LARGE)
            return message

        async def limited_send(message: Message) -> None:
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except _BodyTooLarge:
            pass
        if exceeded:
            # Starlette may convert the multipart parser exception into a 400.
            await rejection()(scope, receive, send)
