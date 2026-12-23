"""Build catalogue.json from packages/*/package.json.

    python scripts/build_catalogue.py            # folder sources, for development
    python scripts/build_catalogue.py --zip URL  # zip each package into dist/ and pin its SHA-256;
                                                 # URL is where the zips will be published
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("id", "name", "version", "description", "category", "author", "min_core", "connectors", "agents",
          "permissions")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", metavar="BASE_URL")
    args = ap.parse_args()
    entries = []
    for mf in sorted((ROOT / "packages").glob("*/package.json")):
        m = json.loads(mf.read_text(encoding="utf-8"))
        e = {k: m[k] for k in FIELDS if k in m}
        e["sample_note"] = (m.get("sample") or {}).get("note", "")
        if args.zip:
            dist = ROOT / "dist"
            dist.mkdir(exist_ok=True)
            z = dist / f"{m['id']}-{m['version']}.zip"
            with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in sorted(mf.parent.rglob("*")):
                    if f.is_file() and "__pycache__" not in f.parts:
                        zf.write(f, f.relative_to(mf.parent).as_posix())
            sha = hashlib.sha256(z.read_bytes()).hexdigest()
            e["source"] = {"type": "zip", "url": f"{args.zip.rstrip('/')}/{z.name}", "sha256": sha}
        else:
            e["source"] = {"type": "folder", "path": f"packages/{mf.parent.name}"}
        entries.append(e)
    out = {"schema": 2, "name": "TeckGrow packages", "packages": entries}
    (ROOT / "catalogue.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"catalogue.json: {len(entries)} packages")


if __name__ == "__main__":
    main()
