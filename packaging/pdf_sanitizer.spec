# PyInstaller-Bauplan. Aufruf im Hauptordner: pyinstaller packaging/pdf_sanitizer.spec
# Mit der Umgebungsvariable OBERFLAECHE=tk entsteht die schlanke Fassung.
# ZIEL_ARCH=arm64 baut auf einem Intel-Mac für Apple-Chips (alle Pakete müssen dafür universal2 sein).
import os
import re
import sys
from pathlib import Path

root = Path(SPECPATH).parent
version = re.search(
    r'^__version__ = "(.+)"', (root / "pdf_sanitizer/__init__.py").read_text("utf-8"), re.M)[1]
use_tk = os.environ.get("OBERFLAECHE") == "tk"
name = "PDF-Sanitizer-Schlank" if use_tk else "PDF-Sanitizer"

# Die App braucht weder Netzwerk noch weitere Bildformate.
excludes = [
    "ssl", "_ssl", "_hashlib", "lxml.objectify", "lxml.html", "lxml.isoschematron",
    "PIL._avif", "PIL.AvifImagePlugin", "PIL._webp", "PIL.WebPImagePlugin",
    "PIL._imagingft", "PIL._imagingtk", "PIL.ImageTk", "PIL.ImageQt",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork",
]
excludes += ["PySide6", "shiboken6"] if use_tk else ["tkinter", "_tkinter"]
unused = re.compile(
    r"lib(ssl|crypto)|avif|libwebp|libsharpyuv"
    r"|PySide6/.*(opengl32sw|qdirect2d|translations/|imageformats/|/tls/|networkinformation"
    r"|Qt6?(Network|Svg|Pdf|VirtualKeyboard|Qml|Quick))"
    r"|_?tcl_?data/(tzdata|msgs|encoding/(?!utf|cp1252|iso8859-1\.|ascii|symbol|macRoman\.))"
    r"|tcl[89][^/]*/(tzdata|msgs)|_?tk_?data/(images|demos)|tk[89][^/]*/(images|demos)")


def needed(entry):
    target, source, kind = entry
    # Verknüpfungen auf entfernte Dateien müssen mit weg, sonst ist die Mac-Signatur ungültig.
    paths = [target, source] if kind == "SYMLINK" else [target]
    return not any(unused.search(p.replace("\\", "/")) for p in paths)


a = Analysis(["start_tk.py" if use_tk else "start.py"], pathex=[str(root)], excludes=excludes)
a.binaries = [e for e in a.binaries if needed(e)]
a.datas = [e for e in a.datas if needed(e)]
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, exclude_binaries=True, name=name, console=False,
              target_arch=os.environ.get("ZIEL_ARCH"))
    app = BUNDLE(
        COLLECT(exe, a.binaries, a.datas, name=name),
        name=f"{name}.app",
        bundle_identifier="de.pdf-sanitizer.schlank" if use_tk else "de.pdf-sanitizer.app",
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
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, name=name, console=False)
