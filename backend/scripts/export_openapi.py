"""Write contracts/openapi.json.

Run from backend/: poetry run python -m scripts.export_openapi
"""

from pathlib import Path

from app.api.openapi_export import render_openapi

TARGET = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"

if __name__ == "__main__":
    TARGET.write_text(render_openapi())
    print(f"wrote {TARGET}")
