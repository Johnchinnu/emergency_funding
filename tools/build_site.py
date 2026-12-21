"""Build the static GitHub Pages site: the dashboard page plus the Python service it runs in the browser.

    python tools/build_site.py            # writes _site/
Used by .github/workflows/pages.yml. Only business-logic modules are shipped (no MCP server, no HTTP server).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "bridge_mcp"
OUT = ROOT / "_site"
MODULES = [
    "__init__.py", "errors.py", "money.py", "db.py", "seed.py", "reset.py",
    "permissions.py", "models.py", "service.py", "webui/__init__.py", "webui/router.py",
]


def build() -> Path:
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "py").mkdir(parents=True)
    page = (SRC / "webui" / "static" / "index.html").read_text(encoding="utf-8")
    marker = '<meta charset="utf-8">'
    assert page.count(marker) == 1
    page = page.replace(marker, marker + '\n<meta name="bridge-mode" content="browser">')
    (OUT / "index.html").write_text(page, encoding="utf-8")
    shipped = []
    for rel in MODULES:
        target = OUT / "py" / "bridge_mcp" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SRC / rel, target)
        shipped.append(f"bridge_mcp/{rel}")
    (OUT / "py" / "manifest.json").write_text(json.dumps(shipped), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    return OUT


if __name__ == "__main__":
    print(f"built {build()}")
