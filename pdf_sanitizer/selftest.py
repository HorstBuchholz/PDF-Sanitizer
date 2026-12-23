"""Startprobe für fertig gebaute Programme: `PDF-Sanitizer --selbsttest`."""

import tempfile
from pathlib import Path

import pikepdf

from .document import PdfDocument


def run(window) -> int:
    """Bereinigt ein erzeugtes PDF über das echte Fenster; 0 bedeutet Erfolg."""
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder, "probe.pdf"), Path(folder, "sauber.pdf")
        with pikepdf.new() as pdf:
            pdf.add_blank_page()
            pdf.trailer.Info = pdf.make_indirect(pikepdf.Dictionary(Author="Probe"))
            pdf.save(source)
        window.replacements.collect = False
        if not window._load(source) or window.model.rowCount() == 0:
            return 1
        window.doc.delete_all()
        window.doc.save(target)
        window.doc.close()
        window.doc = None
        with PdfDocument(target) as doc:
            clean = all(e.source == "Dokument" for e in doc.entries())
    return 0 if clean else 1
