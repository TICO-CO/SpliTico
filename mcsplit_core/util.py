"""Small filesystem, download and config helpers."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from urllib.request import Request, urlopen

from .config import CACHE, PACK, ROOT


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def sha512(path: Path) -> str:
    digest = hashlib.sha512()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bootstrap(verbose: bool = True) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    for mod in PACK["mods"]:
        dest = CACHE / mod["file"]
        if dest.is_file() and sha512(dest) == mod["sha512"]:
            if verbose:
                print(f"ok      {mod['name']} {mod['version']} (cached)")
            continue
        if verbose:
            print(f"fetch   {mod['name']} {mod['version']} -> {dest.name}")
        if mod.get("local"):
            source = ROOT / mod["local"]
            if not source.is_file():
                raise RuntimeError(f"local jar missing: {source}")
            shutil.copy2(source, dest)
        else:
            request = Request(mod["url"], headers={"User-Agent": "Mozilla/5.0"})
            tmp = dest.with_name(dest.name + ".part")
            try:
                with urlopen(request, timeout=120) as response, tmp.open("wb") as handle:
                    shutil.copyfileobj(response, handle)
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
        actual = sha512(dest)
        if actual != mod["sha512"]:
            dest.unlink(missing_ok=True)
            raise RuntimeError(f"sha512 mismatch for {mod['name']}: {actual}")
        if verbose:
            print(f"ok      {mod['name']} {mod['version']}")


def merge_properties(path: Path, preset: dict[str, str]) -> None:
    """Set keys in a Java .properties file, keeping unrelated user values."""
    lines = read_text(path).splitlines() if path.is_file() else []
    pending = dict(preset)
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "!")) and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                output.append(f"{key}={pending.pop(key)}")
                continue
        output.append(line)
    if output and output[-1].strip():
        output.append("")
    output += [f"{key}={value}" for key, value in pending.items()]
    write_text(path, "\n".join(output) + "\n")


def read_json(path: Path) -> object | None:
    if not path.is_file():
        return None
    try:
        return json.loads(read_text(path))
    except (OSError, json.JSONDecodeError):
        return None


def write_json(path: Path, data: object) -> None:
    write_text(path, json.dumps(data, indent=2) + "\n")
