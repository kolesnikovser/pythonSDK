"""Regenerate the local demo profile, without touching a live database."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from demo.server import create_app

if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        spec = create_app(Path(folder) / "profile.db").openapi()
    Path("docs/openapi.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
