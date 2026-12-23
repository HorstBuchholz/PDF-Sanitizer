# PDF-Sanitizer

Zeigt alle Metadaten einer PDF-Datei an und löscht oder ersetzt jeden Eintrag einzeln.

**Stand:** Der Kern ist fertig und über die Kommandozeile nutzbar. Fenster-Oberfläche,
Ersetzungsliste sowie Windows- und Mac-Version folgen.

## Was erfasst wird

| Quelle | Löschen | Ersetzen |
| --- | --- | --- |
| Dokumentinfo (Titel, Autor, Programme, Datum, eigene Felder) | ja | ja |
| XMP in Dokument, Seiten und Bildern, je Einzelwert | ja | ja |
| EXIF in JPEG-Bildern, je Tag | ja | nur Textwerte |
| JPEG-Kommentare | ja | ja |
| IPTC/Photoshop-Daten, sonstige Bilddaten, JPEG 2000 | als Block | nein |
| Kommentare: Verfasser, Betreff, Datum, Kennung | ja | ja |
| Anhänge: Beschreibung, Datum | ja | ja |
| Anhänge: Dateiname | nein | ja |
| Private Programmdaten (PieceInfo) | als Block | nur Text und Datum |
| Signaturangaben, Ebenen-Ersteller, Sprache | ja | nur Text und Datum |
| Dateikennung (ID) | wird neu erzeugt | nein |

Nicht erfasst werden Seiteninhalte, Kommentartexte, der Inhalt von Anhängen, Metadaten in
Schriften und Farbprofilen sowie Kommentare im JPEG-2000-Datenstrom.

## Verhalten

- Das Original wird nie überschrieben, gespeichert wird immer eine neue Datei.
- Die Datei wird vollständig neu geschrieben, frühere Fassungen bleiben nicht darin zurück.
- Weder diese App noch die verwendete PDF-Bibliothek trägt sich in die Datei ein.
- Passwortgeschützte PDFs bleiben geschützt.
- Digitale Signaturen werden durch jede Änderung ungültig.

## Nutzung

Benötigt Python 3.11 oder neuer.

```
pip install .
pdf-sanitizer datei.pdf                                     # Einträge auflisten
pdf-sanitizer datei.pdf --loeschen Info:/Title --ersetzen Info:/Author "Neuer Name"
pdf-sanitizer datei.pdf --alles-loeschen -o sauber.pdf
```

## Tests

```
pip install -e ".[dev]"
pytest
```

Die Tests erzeugen ihre PDFs selbst. Bitte keine echten Dokumente in dieses öffentliche
Repository hochladen.
