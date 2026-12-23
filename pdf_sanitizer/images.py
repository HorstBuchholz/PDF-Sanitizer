"""Metadaten in eingebetteten JPEG- und JPEG-2000-Bildern.

Die Bilddaten selbst werden nie neu kodiert.
"""

import struct
from dataclasses import dataclass

from .exif import ExifBlock, ExifError
from .fields import Field, describe_bytes
from .xmp import XmpError, XmpPacket

_EXIF = b"Exif\0\0"
_XMP = b"http://ns.adobe.com/xap/1.0/\0"
_XMP_EXT = b"http://ns.adobe.com/xmp/extension/\0"
_ICC = b"ICC_PROFILE\0"
_MAX_SEGMENT = 65533


class ImageError(ValueError):
    """Das Bild hat einen unerwarteten Aufbau."""


@dataclass
class _Segment:
    marker: int
    payload: bytes | None  # None: gelöscht
    prefix: bytes = b""
    block: ExifBlock | XmpPacket | None = None

    def current(self) -> bytes | None:
        if self.payload is None:
            return None
        if self.block is None:
            return self.payload
        body = self.block.to_bytes()
        return None if body is None else self.prefix + body


class JpegMetadata:
    def __init__(self, data: bytes):
        if data[:2] != b"\xff\xd8":
            raise ImageError("kein JPEG")
        self._segments: list[_Segment] = []
        pos = 2
        while True:
            while data[pos:pos + 2] == b"\xff\xff":  # erlaubte Füllbytes
                pos += 1
            if pos + 4 > len(data) or data[pos] != 0xFF:
                raise ImageError("beschädigte JPEG-Struktur")
            marker = data[pos + 1]
            if marker == 0xDA:  # ab hier folgen die Bilddaten
                self._rest = data[pos:]
                break
            (length,) = struct.unpack_from(">H", data, pos + 2)
            if length < 2:
                raise ImageError("beschädigte JPEG-Struktur")
            self._segments.append(self._parse(marker, data[pos + 4:pos + 2 + length]))
            pos += 2 + length

    @staticmethod
    def _parse(marker: int, payload: bytes) -> _Segment:
        segment = _Segment(marker, payload)
        try:
            if marker == 0xE1 and payload.startswith(_EXIF):
                segment.block, segment.prefix = ExifBlock(payload[6:]), _EXIF
            elif marker == 0xE1 and payload.startswith(_XMP):
                segment.block, segment.prefix = XmpPacket(payload[len(_XMP):]), _XMP
        except (ExifError, XmpError):
            pass  # wird unten als Ganzes zum Löschen angeboten
        return segment

    def fields(self) -> list[Field]:
        result = []
        for i, seg in enumerate(self._segments):
            if seg.payload is None:
                continue
            if seg.block is not None:
                for f in seg.block.fields():
                    f.key = f"{i}/{f.key}"
                    if isinstance(seg.block, XmpPacket):
                        f.name = f"XMP {f.name}"
                    result.append(f)
                continue
            name = self._opaque_name(seg)
            if name is None:
                continue
            is_comment = seg.marker == 0xFE
            value = (seg.payload.rstrip(b"\0").decode("utf-8", "replace")
                     if is_comment else describe_bytes(seg.payload))
            result.append(Field(
                f"{i}/{name}", name, value,
                lambda seg=seg: setattr(seg, "payload", None),
                (lambda new, seg=seg: setattr(seg, "payload", new.encode()))
                if is_comment else None))
        return result

    @staticmethod
    def _opaque_name(seg: _Segment) -> str | None:
        """Bezeichnung nur für Segmente, die keine Bilddarstellung steuern."""
        m, p = seg.marker, seg.payload
        if m == 0xFE:
            return "JPEG-Kommentar"
        if m == 0xE0:
            return "JFIF-Vorschaubild" if p.startswith(b"JFXX\0") else None
        if m == 0xE1:
            if p.startswith(_EXIF):
                return "EXIF (nicht lesbar)"
            return "XMP-Erweiterung" if p.startswith(_XMP_EXT) else "APP1-Daten"
        if m == 0xE2 and p.startswith(_ICC):
            return None
        if m == 0xED:
            return "IPTC/Photoshop-Daten"
        if 0xE2 <= m <= 0xEF and m != 0xEE:  # APP14 legt den Farbraum fest
            return f"APP{m - 0xE0}-Daten"
        return None

    def to_bytes(self) -> bytes:
        out = bytearray(b"\xff\xd8")
        for seg in self._segments:
            payload = seg.current()
            if payload is None:
                continue
            if len(payload) > _MAX_SEGMENT:
                raise ValueError("Der neue Wert ist zu lang für dieses Bild.")
            out += struct.pack(">BBH", 0xFF, seg.marker, len(payload) + 2) + payload
        return bytes(out) + self._rest


class Jpeg2000Metadata:
    def __init__(self, data: bytes):
        self._boxes: list[tuple[bytes, bytes] | None] = []
        if data[:2] == b"\xff\x4f":  # reiner Codestream ohne Metadaten-Boxen
            self._boxes.append((b"", data))
            return
        if data[4:8] != b"jP  ":
            raise ImageError("keine JP2-Datei")
        pos = 0
        while pos < len(data):
            if pos + 8 > len(data):
                raise ImageError("beschädigte JP2-Struktur")
            length, kind = struct.unpack_from(">I4s", data, pos)
            if length == 1 and pos + 16 <= len(data):
                (length,) = struct.unpack_from(">Q", data, pos + 8)
            elif length == 0:
                length = len(data) - pos
            if length < 8 or pos + length > len(data):
                raise ImageError("beschädigte JP2-Struktur")
            self._boxes.append((kind, data[pos:pos + length]))
            pos += length

    def fields(self) -> list[Field]:
        names = {b"xml ": "XML-Daten", b"uuid": "UUID-Daten (z. B. XMP, EXIF)", b"uinf": "UUID-Info"}
        return [
            Field(f"{i}/{box[0].decode()}", names[box[0]], describe_bytes(box[1]),
                  lambda i=i: self._boxes.__setitem__(i, None))
            for i, box in enumerate(self._boxes) if box and box[0] in names
        ]

    def to_bytes(self) -> bytes:
        return b"".join(box[1] for box in self._boxes if box)
