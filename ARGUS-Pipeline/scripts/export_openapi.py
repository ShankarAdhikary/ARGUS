"""Write the API contract (openapi-mvp-v1.json) from the running code, or check that it is current.

    python scripts/export_openapi.py            # rewrite openapi-mvp-v1.json
    python scripts/export_openapi.py --check    # exit 1 if the file is stale (also enforced by tests/unit/test_openapi_contract.py)

The contract is generated, never hand-edited: change an endpoint, run this, commit the file.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "openapi-mvp-v1.json"


def render(app) -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("VOICEPRINT_ENABLED", "false")      # the default deployment: optional routers are not part of the contract
    from main import app

    fresh = render(app)
    current = CONTRACT.read_text(encoding="utf-8") if CONTRACT.exists() else ""
    if "--check" in argv:
        if fresh != current:
            print(f"{CONTRACT.name} is out of date: run `python scripts/export_openapi.py` and commit it.", file=sys.stderr)
            return 1
        print(f"{CONTRACT.name} is up to date.")
        return 0
    CONTRACT.write_text(fresh, encoding="utf-8")
    print(f"wrote {CONTRACT.name}: {len(json.loads(fresh)['paths'])} paths")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
