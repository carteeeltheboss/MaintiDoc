"""Download the pinned CPU model set into the ignored .local directories."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "scripts" / "model-assets.json"
CHUNK_SIZE = 1024 * 1024


def digest_file(path: Path, algorithm: str) -> str:
    digest = hashlib.sha256() if algorithm == "sha256" else hashlib.sha1()
    if algorithm == "git-blob-sha1":
        digest.update(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def valid(path: Path, asset: dict) -> bool:
    if not path.is_file() or path.stat().st_size != asset["size"]:
        return False
    algorithm = asset["algorithm"]
    return algorithm == "size" or digest_file(path, algorithm) == asset["digest"]


def fetch(asset: dict) -> None:
    target = (ROOT / asset["path"]).resolve()
    if not target.is_relative_to(ROOT):
        raise ValueError(f"Unsafe asset path: {asset['path']}")
    if valid(target, asset):
        print(f"cached {asset['path']}", flush=True)
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    if offset >= asset["size"]:
        partial.unlink()
        offset = 0

    headers = {"User-Agent": "MaintiDoc-model-bootstrap/1.0"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(asset["url"], headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=60)
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not download {asset['path']}: {exc.reason}") from exc

    with response:
        if offset and response.status != 206:
            partial.unlink(missing_ok=True)
            offset = 0
        mode = "ab" if offset else "wb"
        received = offset
        with partial.open(mode) as output:
            while chunk := response.read(CHUNK_SIZE):
                output.write(chunk)
                received += len(chunk)
                if received == asset["size"] or received % (64 * CHUNK_SIZE) < CHUNK_SIZE:
                    print(f"downloading {asset['path']}: {received}/{asset['size']} bytes", flush=True)

    if not valid(partial, asset):
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded asset failed size or checksum validation: {asset['path']}")
    os.replace(partial, target)
    print(f"ready {asset['path']}", flush=True)


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    for asset in manifest["assets"]:
        fetch(asset)
    print(f"All {len(manifest['assets'])} pinned model and OCR assets are ready.", flush=True)


if __name__ == "__main__":
    main()
