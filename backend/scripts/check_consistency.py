from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.db import SessionLocal  # noqa: E402
from backend.app.services.consistency import combined_consistency_report  # noqa: E402
from backend.app.services.craft import load_recipe_cache  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        load_recipe_cache(db)
        report = combined_consistency_report(db)
    print(
        json.dumps(
            {
                "ok": report.ok,
                "errors": report.errors,
                "warnings": report.warnings,
                "stats": report.stats,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

