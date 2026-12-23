# PyInstaller-Bauplan. Aufruf im Hauptordner: pyinstaller packaging/pdf_sanitizer.spec
import re
import sys
from pathlib import Path

root = Path(SPECPATH).parent
version = re.search(
    r'^__version__ = "(.+)"', (root / "pdf_sanitizer/__init__.py").read_text("utf-8"), re.M)[1]

a = Analysis(
    ["start.py"],
    pathex=[str(root)],
    excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork"],
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, exclude_binaries=True, name="PDF-Sanitizer", console=False)
    app = BUNDLE(
        COLLECT(exe, a.binaries, a.datas, name="PDF-Sanitizer"),
        name="PDF-Sanitizer.app",
        bundle_identifier="de.pdf-sanitizer.app",
        version=version,
        info_plist={
            "CFBundleDevelopmentRegion": "de",
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "PDF",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["com.adobe.pdf"],
            }],
        },
    )
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="PDF-Sanitizer", console=False)
