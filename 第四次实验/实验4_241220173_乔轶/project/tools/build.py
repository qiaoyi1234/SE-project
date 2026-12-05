"""Build a self-contained standard-library .pyz, checking syntax before packaging."""

import compileall
import hashlib
import json
import shutil
import tempfile
import zipapp
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    if not compileall.compile_dir(root / "market", quiet=1):
        raise SystemExit("Syntax compilation failed")
    output = root / "dist"
    output.mkdir(exist_ok=True)
    target = output / "campus-market.pyz"
    with tempfile.TemporaryDirectory() as temporary:
        stage = Path(temporary)
        shutil.copytree(
            root / "market", stage / "market", ignore=shutil.ignore_patterns("__pycache__")
        )
        zipapp.create_archive(stage, target, main="market.__main__:main", compressed=True)
    manifest = {
        "artifact": target.name,
        "bytes": target.stat().st_size,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "command": "python dist/campus-market.pyz --seed-demo",
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
