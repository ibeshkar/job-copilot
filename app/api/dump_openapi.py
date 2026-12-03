# What: writes the API's OpenAPI schema to a file, for generating the typed web client.
# Run: uv run python -m app.api.dump_openapi web/openapi.json
# Used by: web/package.json ("gen:api"), CI (fails if the committed client is stale).

import json
import sys
from pathlib import Path

from app.api.main import create_app


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "web/openapi.json")
    schema = create_app().openapi()
    target.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {target} ({len(schema.get('paths', {}))} paths)")


if __name__ == "__main__":
    main()
