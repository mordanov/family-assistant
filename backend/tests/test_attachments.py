import asyncio
from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path
from stat import S_IMODE
from typing import Annotated
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, File, UploadFile
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from app.api.v1.schemas.assistant import AttachmentKind
from app.core.errors import ApiError, ErrorCode, install_error_handlers
from app.core.logging import request_context_middleware
from app.domains.capture.attachment_models import AttachmentRow
from app.domains.capture.attachments import (
    UploadLimitMiddleware,
    attachment_path,
    attachment_view,
)
from app.domains.capture.attachments import (
    upload as store_upload,
)
from app.domains.identity.content_access import ContentAccess
from app.domains.identity.models import Family, User
from app.infrastructure.db import Database
from tests.conftest import TEST_DATABASE_URL


@pytest.fixture
async def storage() -> AsyncIterator[tuple[Database, ContentAccess]]:
    db = Database(TEST_DATABASE_URL)
    async with db.sessionmaker() as session:
        family = Family(name="Upload test", timezone="UTC")
        session.add(family)
        await session.flush()
        member = User(family_id=family.id, display_name="Uploader", role="member")
        session.add(member)
        await session.commit()
    try:
        yield db, ContentAccess(family_id=family.id, member_id=member.id)
    finally:
        await db.dispose()


def part(data: bytes, media_type: str = "text/plain") -> UploadFile:
    return UploadFile(
        BytesIO(data),
        filename="../../not-a-storage-key",
        headers=Headers({"content-type": media_type}),
    )


async def upload_with_default_budgets(
    db: AsyncSession,
    access: ContentAccess,
    root: Path,
    max_bytes: int,
    key: UUID,
    kind: AttachmentKind,
    file: UploadFile,
) -> AttachmentRow:
    return await store_upload(db, access, root, max_bytes, 1024**3, 5 * 1024**3, key, kind, file)


async def files_in(path: Path) -> list[Path]:
    return await run_in_threadpool(lambda: list(path.iterdir()))


async def test_concurrent_upload_replay_keeps_one_private_file(
    storage: tuple[Database, ContentAccess], tmp_path: Path
) -> None:
    db, access = storage
    key = uuid4()
    # Large enough to span chunks, with a multibyte character over the chunk boundary.
    contents = b"x" * (64 * 1024 - 1) + "ü".encode()

    async def send(media_type: str) -> AttachmentRow:
        async with db.sessionmaker() as session:
            return await upload_with_default_budgets(
                session, access, tmp_path, len(contents), key, "file", part(contents, media_type)
            )

    original, replay = await asyncio.gather(send("text/plain"), send("text/plain; charset=UTF-8"))
    assert replay.id == original.id
    assert original.created_by == access.member_id
    assert original.family_id == access.family_id
    view = attachment_view(original)
    assert (view.kind, view.size_bytes, view.duration_ms) == ("file", len(contents), None)
    path = attachment_path(tmp_path, view.id)
    assert path == tmp_path / str(view.id)
    assert path.read_bytes() == contents
    assert S_IMODE(path.stat().st_mode) == 0o600
    assert await files_in(tmp_path) == [path]

    async with db.sessionmaker() as session:
        with pytest.raises(ApiError) as error:
            await upload_with_default_budgets(
                session, access, tmp_path, 20, key, "file", part(b"different")
            )
    assert error.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED
    assert await files_in(tmp_path) == [path]


async def test_ambiguous_commit_keeps_bytes_and_matching_replay_can_repair(
    storage: tuple[Database, ContentAccess], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, access = storage
    key = uuid4()
    content = b"Original bytes"
    async with db.sessionmaker() as session:
        commit = session.commit

        async def commit_then_disconnect() -> None:
            await commit()
            raise ConnectionError("commit acknowledgement lost")

        monkeypatch.setattr(session, "commit", commit_then_disconnect)
        with pytest.raises(ConnectionError):
            await upload_with_default_budgets(
                session, access, tmp_path, 20, key, "file", part(content)
            )
    async with db.sessionmaker() as session:
        row = await upload_with_default_budgets(
            session, access, tmp_path, 20, key, "file", part(content)
        )
        path = attachment_path(tmp_path, row.id)
        assert path.read_bytes() == content
        path.unlink()
        replay = await upload_with_default_budgets(
            session, access, tmp_path, 20, key, "file", part(content)
        )
    assert replay.id == row.id
    assert path.read_bytes() == content
    assert await files_in(tmp_path) == [path]


async def test_idempotency_key_includes_media_type_but_is_scoped_to_member(
    storage: tuple[Database, ContentAccess], tmp_path: Path
) -> None:
    db, access = storage
    contents = b"%PDF-1.4\n"
    key = uuid4()
    async with db.sessionmaker() as session:
        second_member = User(family_id=access.family_id, display_name="Another", role="member")
        session.add(second_member)
        await session.commit()
        other = ContentAccess(access.family_id, second_member.id)
        original = await upload_with_default_budgets(
            session, access, tmp_path, 20, key, "file", part(contents)
        )
        with pytest.raises(ApiError) as error:
            await upload_with_default_budgets(
                session, access, tmp_path, 20, key, "file", part(contents, "application/pdf")
            )
        assert error.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED
        second = await upload_with_default_budgets(
            session, other, tmp_path, 20, key, "file", part(contents, "application/pdf")
        )
    assert second.id != original.id
    assert second.created_by == other.member_id
    assert set(await files_in(tmp_path)) == {
        attachment_path(tmp_path, original.id),
        attachment_path(tmp_path, second.id),
    }


async def test_android_m4a_uses_audio_mp4_media_type(
    storage: tuple[Database, ContentAccess], tmp_path: Path
) -> None:
    db, access = storage
    contents = b"\x00\x00\x00\x14ftypM4A \x00\x00\x00\x00M4A "
    key = uuid4()
    async with db.sessionmaker() as session:
        row = await upload_with_default_budgets(
            session, access, tmp_path, 40, key, "audio", part(contents, "audio/x-m4a")
        )
        replay = await upload_with_default_budgets(
            session, access, tmp_path, 40, key, "audio", part(contents, "audio/mp4")
        )
    assert attachment_view(row).media_type == "audio/mp4"
    assert replay.id == row.id
    assert attachment_path(tmp_path, row.id).read_bytes() == contents


@pytest.mark.parametrize(
    ("contents", "media_type", "limit", "status_code"),
    [
        (b"", "text/plain", 10, 422),
        (b"too large", "text/plain", 8, 413),
        (b"not a pdf", "application/pdf", 10, 415),
        (b"hello", "application/octet-stream", 10, 415),
        (b"hello\x00", "text/plain", 10, 415),
        (b"invalid utf-8 suffix\xc3", "text/plain", 30, 415),
    ],
)
async def test_rejected_upload_leaves_no_file(
    tmp_path: Path, contents: bytes, media_type: str, limit: int, status_code: int
) -> None:
    async with AsyncSession() as session:
        with pytest.raises(ApiError) as error:
            await upload_with_default_budgets(
                session,
                ContentAccess(uuid4(), uuid4()),
                tmp_path,
                limit,
                uuid4(),
                "file",
                part(contents, media_type),
            )
    assert error.value.status_code == status_code
    assert await files_in(tmp_path) == []


async def test_upload_cleans_up_when_database_rejects_commit(
    storage: tuple[Database, ContentAccess], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, access = storage
    key = uuid4()

    async def fail_commit() -> None:
        raise IntegrityError(None, None, ValueError("commit rejected"))

    async with db.sessionmaker() as session:
        monkeypatch.setattr(session, "commit", fail_commit)
        with pytest.raises(IntegrityError, match="commit rejected"):
            await upload_with_default_budgets(
                session, access, tmp_path, 10, key, "file", part(b"contents")
            )
    assert await files_in(tmp_path) == []
    async with db.sessionmaker() as session:
        await upload_with_default_budgets(
            session, access, tmp_path, 10, key, "file", part(b"retry")
        )


@pytest.mark.parametrize("declared_length", [None, "5", "999999"])
async def test_upload_limit_rejects_oversized_multipart_stream(declared_length: str | None) -> None:
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(UploadLimitMiddleware, max_bytes=128)
    app.middleware("http")(request_context_middleware)

    @app.post("/api/v1/attachments")
    @app.post("/other")
    async def receive_file(file: Annotated[UploadFile, File()]) -> int:
        return len(await file.read())

    bytes_sent = 0

    async def body(contents: bytes) -> AsyncIterator[bytes]:
        nonlocal bytes_sent
        filename = 'name="file"; filename="note.txt"'
        yield f"--edge\r\nContent-Disposition: form-data; {filename}\r\n\r\n".encode()
        for i in range(0, len(contents), 4096):
            chunk = contents[i : i + 4096]
            bytes_sent += len(chunk)
            yield chunk
        yield b"\r\n--edge--\r\n"

    headers = {"Content-Type": "multipart/form-data; boundary=edge", "X-Request-ID": "upload-test"}
    if declared_length is not None:
        headers["Content-Length"] = declared_length
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        oversized = b"x" * (80 * 1024)
        response = await client.post(
            "/api/v1/attachments", headers=headers, content=body(oversized)
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "payload_too_large"
        assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
        assert bytes_sent < len(oversized)
        response = await client.post("/other", headers=headers, content=body(oversized))
        assert response.json() == len(oversized)
        headers.pop("Content-Length", None)
        response = await client.post(
            "/api/v1/attachments", headers=headers, content=body(b"x" * 128)
        )
        assert response.json() == 128
