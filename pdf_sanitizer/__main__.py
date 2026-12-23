"""Kommandozeile: Einträge auflisten, löschen und ersetzen."""

import argparse
import sys

import pikepdf

from . import __version__
from .document import PdfDocument


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pdf-sanitizer", description=__doc__)
    parser.add_argument("--version", action="version", version=f"PDF-Sanitizer {__version__}")
    parser.add_argument("pdf")
    parser.add_argument("--passwort", default="")
    parser.add_argument("--loeschen", action="append", default=[], metavar="ID")
    parser.add_argument("--ersetzen", action="append", default=[], nargs=2, metavar=("ID", "WERT"))
    parser.add_argument("--alles-loeschen", action="store_true")
    parser.add_argument("-o", "--ausgabe", help="Zieldatei (Standard: NAME_bereinigt.pdf)")
    args = parser.parse_args(argv)

    try:
        with PdfDocument(args.pdf, args.passwort) as doc:
            if not (args.loeschen or args.ersetzen or args.alles_loeschen):
                for e in doc.entries():
                    print(f"{e.id}\n    [{e.source}, {e.location}] {e.name}: {e.value}")
                return 0
            if doc.is_signed:
                print("Achtung: Die digitale Signatur wird durch die Änderung ungültig.",
                      file=sys.stderr)
            for entry_id, value in args.ersetzen:
                doc.replace(entry_id, value)
            doc.delete(*args.loeschen)
            if args.alles_loeschen:
                doc.delete_all()
            target = args.ausgabe or doc.suggested_target
            doc.save(target)
            print(f"Gespeichert: {target}")
    except KeyError as exc:
        print(f"Fehler: Eintrag nicht gefunden: {exc.args[0]}", file=sys.stderr)
        return 1
    except (ValueError, OSError, pikepdf.PdfError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
