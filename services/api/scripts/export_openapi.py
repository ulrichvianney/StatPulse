"""Exporte le schéma OpenAPI dans services/api/openapi.json (source du client TypeScript)."""

import json
from pathlib import Path

from statpulse_api.main import app

OUT = Path(__file__).resolve().parent.parent / "openapi.json"

if __name__ == "__main__":
    OUT.write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"OpenAPI écrit dans {OUT}")
