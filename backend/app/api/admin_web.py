"""Serves the built admin Web UI (a single-page app) at /admin on the API origin."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse, Response

# The UI calls only its own origin; it is never framed.
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def router(static_dir: Path) -> APIRouter:
    root = static_dir.resolve()
    index = root / "index.html"
    api = APIRouter(include_in_schema=False)

    @api.get("/")
    @api.get("/admin")
    async def to_admin() -> RedirectResponse:
        return RedirectResponse("/admin/")

    @api.get("/admin/{path:path}")
    async def admin_ui(path: str) -> Response:
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            # Vite fingerprints everything under assets/, so it can be cached forever.
            cache = (
                "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            )
            return FileResponse(candidate, headers={**_HEADERS, "Cache-Control": cache})
        return FileResponse(index, headers={**_HEADERS, "Cache-Control": "no-store"})

    return api
