"""Zeigt, welche Bestandteile das fertige Programm groß machen (Größen komprimiert)."""

import sys
import zlib
from pathlib import Path


def windows_parts(exe: Path):
    from PyInstaller.archive.readers import CArchiveReader

    for name, entry in CArchiveReader(str(exe)).toc.items():
        yield name.replace("\\", "/"), entry[1], entry[2]


def mac_parts(app: Path):
    for path in app.rglob("*"):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            yield str(path.relative_to(app / "Contents")), len(zlib.compress(data, 6)), len(data)


target = Path(sys.argv[1])
parts = sorted((mac_parts if target.is_dir() else windows_parts)(target), key=lambda p: -p[1])
print(f"Summe: {sum(p[1] for p in parts) / 1e6:.1f} MB, "
      f"entpackt {sum(p[2] for p in parts) / 1e6:.1f} MB, {len(parts)} Dateien")
for name, packed, size in parts:
    if packed > 40_000:
        print(f"{packed / 1e6:7.2f} MB  {size / 1e6:7.2f} MB  {name}")
