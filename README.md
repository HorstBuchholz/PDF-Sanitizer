# PDF-Sanitizer

Zeigt alle Metadaten einer PDF-Datei an und löscht oder ersetzt jeden Eintrag einzeln.

## Fertige Programme

Ein Branch namens `release/VERSION` baut unter „Actions“ Programme für Windows sowie für Macs mit
Apple-Chip und Intel (macOS 15 oder neuer). Der Download steht dort 14 Tage bereit und benötigt
eine GitHub-Anmeldung.

Zum Vergleich entsteht jeweils eine schlanke Fassung („Schlank“) mit einfacherem Fenster. Sie kann
dasselbe, nimmt aber keine Dateien per Ziehen und Ablegen ins Fenster an.

Die Programme sind nicht signiert. Auf dem Mac beim ersten Start unter Systemeinstellungen >
Datenschutz & Sicherheit auf „Dennoch öffnen“ klicken. Unter Windows bei einer
SmartScreen-Warnung „Weitere Informationen“ und dann „Trotzdem ausführen“ wählen.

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
| Bearbeitungsmarken im Seiteninhalt (z. B. `/IceniFontSize`), Kommentare darin | ja | ja |
| Programmspuren: Schlüssel außerhalb des PDF-Standards (z. B. `/Infix`, `/ICUID`) | ja | nur Text |
| Gespeicherte Seiten-Vorschaubilder | ja | nein |
| Private Programmdaten (PieceInfo) | als Block | nur Text und Datum |
| Signaturangaben, Ebenen-Ersteller, Sprache | ja | nur Text und Datum |
| Dateikennung (ID) | wird neu erzeugt | nein |

Gleiche Marken bilden einen gemeinsamen Eintrag mit Anzahl. Standardmarken für Dokumentstruktur,
Barrierefreiheit, Ebenen und Formularfelder bleiben unberührt und werden nicht angezeigt.

Nicht erfasst werden sichtbare Texte, Kommentartexte, der Inhalt von Anhängen, Metadaten in
Schriften und Farbprofilen sowie Kommentare im JPEG-2000-Datenstrom.

## Verhalten

- „PDF schließen“ gibt die Datei frei, ohne die App zu beenden.
- Das Original wird nie überschrieben, gespeichert wird immer eine neue Datei.
- Die Datei wird vollständig neu geschrieben, frühere Fassungen bleiben nicht darin zurück.
- Weder diese App noch die verwendete PDF-Bibliothek trägt sich in die Datei ein.
- Passwortgeschützte PDFs bleiben geschützt.
- Digitale Signaturen werden durch jede Änderung ungültig.

- Ist ein ausgewählter Eintrag nicht mit dem neuen Wert vereinbar (z. B. ein Datum), wird keiner
  der ausgewählten geändert.

## Bearbeitungsspuren

„Bearbeitungsspuren auswählen“ markiert alles, was auf eine nachträgliche Bearbeitung oder das
Programm Infix (Iceni) hinweist. Nicht entfernen lassen sich Spuren, die im Aufbau selbst stecken:
zusammengefasste Seiteninhalte, die Schreibweise der Zeichenbefehle, verschobene Texte und
Abweichungen gegenüber einem vorhandenen Original.

## Ersetzungsliste

Beim Öffnen eines PDFs merkt sich die App die gefundenen Texte (ohne Datumsangaben und
Kennungen) und bietet sie beim Ersetzen an. Die Liste lässt sich bearbeiten, das automatische
Aufnehmen lässt sich abschalten. Sie enthält selbst persönliche Daten und liegt unverschlüsselt
nur auf dem eigenen Rechner, im Anwendungsdaten-Ordner des Benutzerkontos.

## Nutzung

Benötigt Python 3.11 oder neuer.

```
pip install .
pdf-sanitizer-gui                                           # Fenster öffnen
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
