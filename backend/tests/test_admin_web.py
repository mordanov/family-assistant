from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from tests.conftest import make_settings, open_client


@pytest.fixture
async def web(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>admin</html>")
    (tmp_path / "assets" / "app-1a2b.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("nope")
    async for client in open_client(make_settings(admin_static_dir=tmp_path)):
        yield client


async def test_root_redirects_to_admin(web: AsyncClient) -> None:
    response = await web.get("/")
    assert response.status_code == 307
    assert response.headers["location"] == "/admin/"


@pytest.mark.parametrize("path", ["/admin/", "/admin/members", "/admin/audit/deep/link"])
async def test_client_routes_fall_back_to_index(web: AsyncClient, path: str) -> None:
    response = await web.get(path)
    assert response.text == "<html>admin</html>"
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


async def test_fingerprinted_assets_are_cached(web: AsyncClient) -> None:
    response = await web.get("/admin/assets/app-1a2b.js")
    assert response.text == "console.log(1)"
    assert "immutable" in response.headers["cache-control"]


async def test_files_outside_the_build_are_not_served(web: AsyncClient) -> None:
    response = await web.get("/admin/..%2Fsecret.txt")
    assert response.text == "<html>admin</html>"


async def test_api_routes_are_unaffected(web: AsyncClient) -> None:
    response = await web.get("/api/v1/admin/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
