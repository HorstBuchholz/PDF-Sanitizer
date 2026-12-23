"""Findet alle Metadaten eines PDFs und löscht oder ersetzt sie einzeln."""

import os
import re
import shutil
import tempfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream, String

from .fields import Field, describe_bytes
from .images import ImageError, Jpeg2000Metadata, JpegMetadata
from .xmp import XmpError, XmpPacket

_INFO_LABELS = {
    "/Title": "Titel", "/Author": "Autor", "/Subject": "Thema", "/Keywords": "Stichwörter",
    "/Creator": "Erstellt mit", "/Producer": "PDF erzeugt mit", "/CreationDate": "Erstellt am",
    "/ModDate": "Geändert am", "/Trapped": "Überfüllung",
}
_SIGNATURE_LABELS = {
    "/Name": "Unterzeichner", "/M": "Zeitpunkt", "/Location": "Ort", "/Reason": "Grund",
    "/ContactInfo": "Kontakt", "/Prop_Build": "Signatursoftware",
}
_ANNOTATION_LABELS = {
    "/T": "Verfasser", "/Subj": "Betreff", "/CreationDate": "Erstellt am",
    "/M": "Geändert am", "/NM": "Kennung",
}
_PDF_DATE = re.compile(
    r"^D:(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?(?:(Z)(?:00)?'?(?:00)?'?|([+-]\d\d)'?(\d\d)?'?)?$")

# In XML 1.0 und damit in XMP nicht erlaubt.
_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

# qpdf setzt in Zeile 2 eine eigene Bytefolge, an der man das Werkzeug erkennt.
_QPDF_MARK = b"%\xbf\xf7\xa2\xfe"
_NEUTRAL_MARK = b"%\xe2\xe3\xcf\xd3"


def pdf_date_to_iso(text: str) -> str:
    """Wandelt ein PDF-Datum in ISO 8601; Unbekanntes bleibt unverändert."""
    m = _PDF_DATE.match(text.strip())
    if not m:
        return text
    y, mo, d, h, mi, s, z, off_h, off_m = m.groups()
    iso = f"{y}-{mo or '01'}-{d or '01'}T{h or '00'}:{mi or '00'}:{s or '00'}"
    return iso + ("Z" if z else f"{off_h}:{off_m or '00'}" if off_h else "")


def to_pdf_date(text: str) -> str:
    text = text.strip()
    if _PDF_DATE.match(text):
        return text
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"„{text}“ ist kein gültiges Datum. Beispiel: 2026-01-31 oder 2026-01-31T14:30:00"
        ) from None
    result = dt.strftime("D:%Y%m%d%H%M%S")
    if dt.tzinfo is not None:
        z = dt.strftime("%z")
        result += f"{z[:3]}'{z[3:5]}'"
    return result


@dataclass
class Entry:
    """Ein Metadaten-Eintrag, wie ihn Oberfläche und Kommandozeile zeigen."""

    id: str
    source: str
    location: str
    name: str
    value: str
    can_delete: bool
    can_replace: bool
    kind: str = "text"  # "text", "date" (PDF-Datum) oder "required" (darf nicht leer sein)
    _delete: Callable[[], None] | None = field(repr=False, default=None)
    _replace: Callable[[str], None] | None = field(repr=False, default=None)
    _flush: Callable[[], None] | None = field(repr=False, default=None)


class PdfDocument:
    def __init__(self, path: str | Path, password: str = ""):
        self.path = Path(path)
        self._pdf = pikepdf.open(self.path, password=password)
        self._images_without_metadata: set[tuple[int, int]] = set()
        self._entries: list[Entry] | None = None

    def close(self) -> None:
        self._pdf.close()

    def __enter__(self) -> "PdfDocument":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def is_encrypted(self) -> bool:
        return self._pdf.is_encrypted

    @property
    def is_signed(self) -> bool:
        """Ob das PDF digital signiert ist. Jede Änderung macht die Signatur ungültig."""
        return any(self._is_signature(obj) for obj, _, _ in self._walk())

    @property
    def suggested_target(self) -> Path:
        return self.path.with_name(f"{self.path.stem}_bereinigt.pdf")

    # --- Bearbeiten -------------------------------------------------------

    def entries(self) -> list[Entry]:
        if self._entries is None:
            self._entries = list(self._scan())
        return list(self._entries)

    def delete(self, *entry_ids: str) -> None:
        entries = [self._entry(i) for i in entry_ids]
        for entry in entries:
            if entry._delete is None:
                raise ValueError(
                    f"„{entry.name}“ kann nicht gelöscht, sondern nur ersetzt werden.")
        self._run_deletes(entries)

    def delete_all(self) -> None:
        self._run_deletes([e for e in self.entries() if e._delete is not None])

    def replace(self, entry_id: str, value: str) -> None:
        self.replace_many([entry_id], value)

    def replace_many(self, entry_ids: Iterable[str], value: str) -> None:
        """Setzt denselben Wert in alle genannten Einträge, oder ändert bei Fehlern keinen."""
        entries = [self._entry(i) for i in entry_ids]
        if _FORBIDDEN.search(value):
            raise ValueError("Der neue Wert enthält unzulässige Steuerzeichen.")
        for entry in entries:
            if entry._replace is None:
                raise ValueError(
                    f"„{entry.name}“ kann nicht ersetzt, sondern nur gelöscht werden.")
            if entry.kind == "date":
                to_pdf_date(value)
            elif entry.kind == "required" and not value.strip():
                raise ValueError(f"„{entry.name}“ darf nicht leer sein.")

        def run() -> None:
            for entry in entries:
                entry._replace(value)

        self._apply(entries, run)

    def _run_deletes(self, entries: list[Entry]) -> None:
        def run() -> None:
            for entry in entries:
                entry._delete()

        self._apply(entries, run)

    def _entry(self, entry_id: str) -> Entry:
        for entry in self.entries():
            if entry.id == entry_id:
                return entry
        raise KeyError(entry_id)

    def _apply(self, entries: list[Entry], change: Callable[[], None]) -> None:
        try:
            change()
            # Mehrere Einträge teilen sich oft einen Container; jeder wird einmal geschrieben.
            for flush in {id(e._flush): e._flush for e in entries if e._flush}.values():
                flush()
        finally:
            self._entries = None

    # --- Speichern --------------------------------------------------------

    def save(self, target: str | Path) -> None:
        """Schreibt eine vollständig neue Datei ohne Reste früherer Versionen."""
        target = Path(target)
        if target.exists() and target.samefile(self.path):
            raise ValueError("Das Original wird nicht überschrieben. Bitte einen anderen Namen wählen.")
        handle, tmp_name = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(handle, "w+b") as tmp:
                self._pdf.save(
                    tmp,
                    encryption=True if self.is_encrypted else None,
                    fix_metadata_version=False,
                )
                tmp.seek(0)
                head = tmp.read(64)
                pos = head.find(_QPDF_MARK)
                if pos >= 0:
                    tmp.seek(pos)
                    tmp.write(_NEUTRAL_MARK)
            shutil.copymode(self.path, tmp_name)  # mkstemp erlaubt sonst nur dem Besitzer Zugriff
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    # --- Suchen -----------------------------------------------------------

    def _scan(self) -> Iterator[Entry]:
        yield from self._info_entries()
        yield from self._file_id_entry()
        root = self._pdf.Root
        if "/Lang" in root:
            yield from self._dict_entries(root, "Root", "Dokument", "Dokument", {"/Lang": "Sprache"})
        yield from self._xmp_entries(root, "Root", "Dokument")
        for obj, path, location in self._walk():
            yield from self._object_entries(obj, path, location)
        yield from self._attachment_list_entries()

    def _walk(self) -> Iterator[tuple[object, str, str]]:
        """Alle erreichbaren Dictionaries und Streams, Seiten zuerst."""
        root = self._pdf.Root
        pages = [p.obj for p in self._pdf.pages]
        seen = {p.objgen for p in pages} | {root.objgen}
        starts = [(p, f"{p.objgen[0]}.{p.objgen[1]}", f"Seite {i}") for i, p in enumerate(pages, 1)]
        for start in [*starts, (root, "Root", "Dokument")]:
            stack = [start]
            while stack:
                obj, path, location = stack.pop()
                if isinstance(obj, Array):
                    children = [(str(i), c) for i, c in enumerate(obj)]
                else:
                    yield obj, path, location
                    # /Parent führt aus der Seite heraus zurück in das ganze Dokument.
                    children = [(k, obj[k]) for k in sorted(obj.keys()) if k != "/Parent"]
                for key, child in reversed(children):
                    if not isinstance(child, (Array, Dictionary, Stream)):
                        continue
                    child_path = f"{path}{key if key.startswith('/') else '/' + key}"
                    if child.is_indirect:
                        if child.objgen in seen:
                            continue
                        seen.add(child.objgen)
                        child_path = f"{child.objgen[0]}.{child.objgen[1]}"
                    stack.append((child, child_path, location))

    @staticmethod
    def _is_signature(obj) -> bool:
        return isinstance(obj, Dictionary) and (
            obj.get("/Type") in (Name.Sig, Name.DocTimeStamp)
            or ("/ByteRange" in obj and "/Contents" in obj))

    def _object_entries(self, obj, path: str, location: str) -> Iterator[Entry]:
        if path != "Root":
            yield from self._xmp_entries(obj, path, location)
        if "/LastModified" in obj:
            yield from self._dict_entries(
                obj, path, "Programmdaten", location, {"/LastModified": "Zuletzt geändert"})
        if isinstance(obj.get("/PieceInfo"), Dictionary):
            yield from self._piece_info_entries(obj, path, location)
        if self._is_signature(obj):
            yield from self._dict_entries(obj, path, "Signatur", location, _SIGNATURE_LABELS)
        elif "/Rect" in obj and "/Subtype" in obj and obj.Subtype != Name.Widget:
            yield from self._dict_entries(obj, path, "Kommentar", location, _ANNOTATION_LABELS)
        if obj.get("/Type") in (Name.Filespec, Name.F) or "/EF" in obj:
            yield from self._filespec_entries(obj, path, location)
        usage = obj.get("/Usage") if obj.get("/Type") == Name.OCG else None
        if isinstance(usage, Dictionary) and isinstance(usage.get("/CreatorInfo"), Dictionary):
            yield from self._dict_entries(
                usage.CreatorInfo, f"{path}/CreatorInfo", "Ebene", location,
                {"/Creator": "Erstellt mit"})
        if isinstance(obj, Stream) and obj.get("/Subtype") == Name.Image:
            yield from self._image_entries(obj, path, location)

    def _dict_entries(self, obj, path: str, source: str, location: str,
                      labels: dict[str, str]) -> Iterator[Entry]:
        for key, label in labels.items():
            if key in obj:
                yield self._value_entry(obj, key, path, source, location, label)

    def _value_entry(self, obj, key: str, path: str, source: str, location: str,
                     label: str) -> Entry:
        value = obj[key]
        is_name = isinstance(value, Name)
        is_text = isinstance(value, String)
        is_date = key in ("/CreationDate", "/ModDate", "/M", "/LastModified")
        if is_text:
            shown = pdf_date_to_iso(str(value)) if is_date else str(value)
        elif is_name:
            shown = str(value)[1:]
        elif isinstance(value, (Dictionary, Array, Stream)):
            shown = "(strukturierte Daten)"
        else:
            shown = str(value)

        def delete() -> None:
            if key in obj:
                del obj[key]

        def replace(new: str) -> None:
            if is_name:
                obj[key] = Name("/" + new)
            else:
                obj[key] = String(to_pdf_date(new) if is_date else new)

        return self._make(f"{path}:{key}", source, location, label, shown,
                          delete, replace if is_text or is_name else None,
                          kind="date" if is_date and is_text else "required" if is_name else "text")

    @staticmethod
    def _make(id_: str, source: str, location: str, name: str, value: str,
              delete=None, replace=None, flush=None, kind: str = "text") -> Entry:
        return Entry(id_, source, location, name, value, delete is not None, replace is not None,
                     kind, delete, replace, flush)

    def _info_entries(self) -> Iterator[Entry]:
        trailer = self._pdf.trailer
        info = trailer.get("/Info")
        if not isinstance(info, Dictionary):
            return

        def drop_if_empty() -> None:
            if "/Info" in trailer and not list(trailer.Info.keys()):
                del trailer["/Info"]

        # pikepdf liefert Schlüssel ohne feste Reihenfolge.
        known = [k for k in _INFO_LABELS if k in info]
        for key in [*known, *sorted(set(info.keys()) - set(known))]:
            entry = self._value_entry(info, key, "Info", "Dokumentinfo", "Dokument",
                                      _INFO_LABELS.get(key, key[1:]))
            entry._flush = drop_if_empty
            yield entry

    def _file_id_entry(self) -> Iterator[Entry]:
        trailer = self._pdf.trailer
        if "/ID" not in trailer:
            return
        value = " / ".join(bytes(part).hex() for part in trailer.ID)

        def delete() -> None:
            if "/ID" in trailer:
                del trailer["/ID"]

        # Bei Verschlüsselung geht die Kennung in den Schlüssel ein.
        yield self._make("Trailer:/ID", "Dokument", "Dokument",
                         "Dateikennung (wird beim Löschen neu erzeugt)", value,
                         None if self.is_encrypted else delete)

    def _xmp_entries(self, owner, path: str, location: str) -> Iterator[Entry]:
        stream = owner.get("/Metadata")
        if not isinstance(stream, Stream):
            return

        def drop() -> None:
            if "/Metadata" in owner:
                del owner["/Metadata"]

        try:
            data = stream.read_bytes()
            packet = XmpPacket(data)
        except (XmpError, pikepdf.PdfError):
            yield self._make(f"{path}:XMP", "XMP", location, "XMP (nicht lesbar)",
                             "(beschädigte Daten)", drop)
            return
        fields = packet.fields()
        if not fields:
            yield self._make(f"{path}:XMP", "XMP", location, "XMP (ohne Inhalt)",
                             describe_bytes(data), drop)
            return

        def flush() -> None:
            new = packet.to_bytes()
            if new is None:
                drop()
            else:
                stream.write(new)

        yield from self._wrap(fields, f"{path}:XMP", "XMP", location, flush)

    def _wrap(self, fields: list[Field], path: str, source: str, location: str,
              flush: Callable[[], None]) -> Iterator[Entry]:
        for f in fields:
            yield self._make(f"{path}/{f.key}", source, location, f.name, f.value,
                             f.delete, f.replace, flush)

    def _piece_info_entries(self, owner, path: str, location: str) -> Iterator[Entry]:
        pieces = owner.PieceInfo

        def drop_if_empty() -> None:
            if "/PieceInfo" in owner and not list(owner.PieceInfo.keys()):
                del owner["/PieceInfo"]

        for app in sorted(pieces.keys()):
            entry = self._value_entry(pieces, app, f"{path}/PieceInfo", "Programmdaten", location,
                                      f"Daten von {app[1:]}")
            entry._flush = drop_if_empty
            yield entry

    # --- Anhänge ----------------------------------------------------------

    def _attachment_tree(self):
        names = self._pdf.Root.get("/Names")
        tree = names.get("/EmbeddedFiles") if isinstance(names, Dictionary) else None
        return pikepdf.NameTree(tree) if isinstance(tree, Dictionary) else None

    def _filespec_entries(self, spec, path: str, location: str) -> Iterator[Entry]:
        for key, label in (("/UF", "Dateiname"), ("/F", "Dateiname (alte Schreibweise)")):
            if isinstance(spec.get(key), String):
                # Ohne Namen lässt sich ein Anhang nicht mehr öffnen, daher nur Ersetzen.
                yield self._make(
                    f"{path}:{key}", "Anhang", location, label, str(spec[key]), None,
                    lambda new, key=key: self._rename_attachment(spec, key, new),
                    kind="required")
        yield from self._dict_entries(spec, path, "Anhang", location, {"/Desc": "Beschreibung"})
        files = spec.get("/EF")
        if not isinstance(files, Dictionary):
            return
        seen = set()
        for key in sorted(files.keys()):
            stream = files[key]
            if not isinstance(stream, Stream) or stream.objgen in seen:
                continue
            seen.add(stream.objgen)
            params = stream.get("/Params")
            if isinstance(params, Dictionary):
                yield from self._dict_entries(
                    params, f"{path}/EF{key}/Params", "Anhang", location,
                    {"/CreationDate": "Erstellt am", "/ModDate": "Geändert am",
                     "/Mac": "Mac-Dateiinfo"})

    def _rename_attachment(self, spec, key: str, new: str) -> None:
        old = str(spec[key])
        spec[key] = String(new)
        tree = self._attachment_tree()
        if tree is not None and old in tree and tree[old].objgen == spec.objgen:
            self._rename_tree_key(tree, old, new)

    @staticmethod
    def _rename_tree_key(tree, old: str, new: str) -> None:
        if new == old:
            return
        candidate, n = new, 2
        while candidate in tree:
            candidate, n = f"{new} ({n})", n + 1
        value = tree[old]
        del tree[old]
        tree[candidate] = value

    def _attachment_list_entries(self) -> Iterator[Entry]:
        """Listennamen, die vom angezeigten Dateinamen abweichen."""
        tree = self._attachment_tree()
        if tree is None:
            return
        for key, spec in list(tree.items()):
            name = str(key)
            shown = [str(spec[k]) for k in ("/UF", "/F") if k in spec]
            if name in shown:
                continue

            def replace(new: str, name: str = name) -> None:
                self._rename_tree_key(tree, name, new)

            yield self._make(f"EmbeddedFiles:{name}", "Anhang", "Dokument",
                             "Name in der Anhangsliste", name, None, replace,
                             kind="required")

    # --- Bilder -----------------------------------------------------------

    def _image_entries(self, image, path: str, location: str) -> Iterator[Entry]:
        if image.objgen in self._images_without_metadata:
            return
        filters = image.get("/Filter")
        names = [str(f) for f in filters] if isinstance(filters, Array) else [str(filters)]
        if names[-1] not in ("/DCTDecode", "/JPXDecode"):
            return
        parms = image.get("/DecodeParms")
        if isinstance(parms, Array):
            parms = parms[-1]
        try:
            data = image.read_raw_bytes()
            if len(names) == 2 and names[0] == "/FlateDecode":
                data = zlib.decompress(data)
            elif len(names) > 1:
                raise ImageError("ungewöhnliche Filterkette")
            meta = JpegMetadata(data) if names[-1] == "/DCTDecode" else Jpeg2000Metadata(data)
        except (ImageError, zlib.error, pikepdf.PdfError):
            # Nicht stillschweigend übergehen: hier könnten Metadaten verborgen sein.
            yield self._make(f"{path}:Bild", "Bild", location, "Bild nicht prüfbar",
                             "(ungewöhnlicher oder beschädigter Aufbau)")
            return
        fields = meta.fields()
        if not fields:
            self._images_without_metadata.add(image.objgen)
            return

        def flush() -> None:
            image.write(meta.to_bytes(), filter=Name(names[-1]),
                        decode_parms=parms if isinstance(parms, Dictionary) else None)

        yield from self._wrap(fields, f"{path}:Bild", "Bild", location, flush)
