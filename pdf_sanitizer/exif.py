"""Ändert einzelne EXIF-Tags direkt im TIFF-Block.

Alle übrigen Tags bleiben byteweise an ihrem Platz, damit herstellerspezifische
Daten mit eigenen Offsets lesbar bleiben.
"""

import struct
from dataclasses import dataclass

from PIL import ExifTags

from .fields import Field, describe_bytes

_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
_SUB_IFDS = {0x8769: "Exif", 0x8825: "GPS", 0xA005: "Interop"}
_THUMB_OFFSET, _THUMB_LENGTH = 0x0201, 0x0202
_XP_TAGS = range(0x9C9B, 0x9CA0)
_ASCII = 2


class ExifError(ValueError):
    """Der EXIF-Block ist beschädigt."""


@dataclass
class _Tag:
    ifd: str
    ifd_offset: int
    offset: int  # Position des 12-Byte-Eintrags
    tag: int
    type: int
    count: int
    data_offset: int
    size: int


class ExifBlock:
    def __init__(self, data: bytes):
        self._buf = bytearray(data)
        if data[:2] not in (b"II", b"MM"):
            raise ExifError("keine TIFF-Kennung")
        self._endian = "<" if data[:2] == b"II" else ">"
        self._check_layout()

    def to_bytes(self) -> bytes | None:
        return bytes(self._buf) if self._tags() else None

    def _check_layout(self) -> None:
        """Lehnt Blöcke ab, in denen sich Bereiche überlappen.

        Dort würde das Löschen eines Tags ein anderes beschädigen; solche Blöcke
        lassen sich nur als Ganzes entfernen.
        """
        tags = self._tags()
        if len({(t.ifd, t.tag) for t in tags}) < len(tags):
            raise ExifError("doppelte Tags")
        areas = [(o, 2 + 12 * self._get("H", o)[0] + 4) for o in self._tables]
        used = [(0, 8), *areas, *((t.data_offset, t.size) for t in tags if t.size > 4)]
        start, length = self._find("Vorschau", _THUMB_OFFSET), self._find("Vorschau", _THUMB_LENGTH)
        if start and length:
            used.append((self._get("I", start.offset + 8)[0], self._get("I", length.offset + 8)[0]))
        used.sort()
        for (a, size), (b, _) in zip(used, used[1:]):
            if a + size > b:
                raise ExifError("überlappende Bereiche")

    def _get(self, fmt: str, offset: int):
        try:
            return struct.unpack_from(self._endian + fmt, self._buf, offset)
        except struct.error as exc:
            raise ExifError("Offset außerhalb des Blocks") from exc

    def _put(self, fmt: str, offset: int, *values) -> None:
        struct.pack_into(self._endian + fmt, self._buf, offset, *values)

    def _tags(self) -> list[_Tag]:
        result: list[_Tag] = []
        seen: set[int] = set()

        def read(name: str, offset: int) -> int:
            if offset in seen:
                return 0
            seen.add(offset)
            (count,) = self._get("H", offset)
            subs = []
            for i in range(count):
                pos = offset + 2 + 12 * i
                tag, typ, num = self._get("HHI", pos)
                size = _SIZES.get(typ, 1) * num
                data_offset = pos + 8 if size <= 4 else self._get("I", pos + 8)[0]
                if data_offset + size > len(self._buf):
                    raise ExifError("Wert außerhalb des Blocks")
                result.append(_Tag(name, offset, pos, tag, typ, num, data_offset, size))
                if tag in _SUB_IFDS:
                    subs.append((_SUB_IFDS[tag], self._get("I", pos + 8)[0]))
            next_pos = offset + 2 + 12 * count
            following = self._get("I", next_pos)[0] if next_pos + 4 <= len(self._buf) else 0
            for sub in subs:
                read(*sub)
            return following

        following = read("Bild", self._get("I", 4)[0])
        if following:
            read("Vorschau", following)
        self._tables = seen
        return result

    def fields(self) -> list[Field]:
        result = []
        for t in self._tags():
            if t.tag in _SUB_IFDS or (t.ifd == "Vorschau" and t.tag == _THUMB_LENGTH):
                continue
            names = ExifTags.GPSTAGS if t.ifd == "GPS" else ExifTags.TAGS
            name = names.get(t.tag, f"Tag 0x{t.tag:04X}")
            if t.ifd == "Vorschau" and t.tag == _THUMB_OFFSET:
                name = "Vorschaubild"
            key = f"EXIF/{t.ifd}/{t.tag:04X}"
            textual = t.type == _ASCII or t.tag in _XP_TAGS
            result.append(Field(
                key, f"EXIF {t.ifd}: {name}", self._value(t),
                lambda t=t: self._delete(t.ifd, t.tag),
                (lambda new, t=t: self._replace(t.ifd, t.tag, new)) if textual else None))
        return result

    def _value(self, t: _Tag) -> str:
        raw = bytes(self._buf[t.data_offset:t.data_offset + t.size])
        if t.ifd == "Vorschau" and t.tag == _THUMB_OFFSET:
            return "(verkleinertes Bild)"
        if t.tag in _XP_TAGS:
            return raw.decode("utf-16-le", "replace").rstrip("\0")
        if t.type == _ASCII:
            return raw.rstrip(b"\0").decode("utf-8", "replace")
        if t.tag == 0x9286 and raw[:8] == b"ASCII\0\0\0":
            return raw[8:].rstrip(b"\0 ").decode("ascii", "replace")
        formats = {3: "H", 4: "I", 8: "h", 9: "i", 11: "f", 12: "d"}
        if t.type in formats and t.count <= 16:
            return ", ".join(map(str, self._get(f"{t.count}{formats[t.type]}", t.data_offset)))
        if t.type in (5, 10) and t.count <= 16:
            nums = self._get(f"{t.count * 2}{'I' if t.type == 5 else 'i'}", t.data_offset)
            return ", ".join(f"{a / b:.6g}" if b else f"{a}/0" for a, b in zip(nums[::2], nums[1::2]))
        if t.count <= 4 and t.type in (1, 6):
            return ", ".join(map(str, raw))
        return describe_bytes(raw)

    def _find(self, ifd: str, tag: int) -> _Tag | None:
        return next((t for t in self._tags() if t.ifd == ifd and t.tag == tag), None)

    def _wipe(self, offset: int, size: int) -> None:
        self._buf[offset:offset + size] = bytes(size)

    def _delete(self, ifd: str, tag: int) -> None:
        t = self._find(ifd, tag)
        if t is None:
            return
        if ifd == "Vorschau" and tag == _THUMB_OFFSET:
            length = self._find(ifd, _THUMB_LENGTH)
            if length:
                start = self._get("I", t.offset + 8)[0]
                size = self._get("I", length.offset + 8)[0]
                end = min(start + size, len(self._buf))
                self._wipe(start, max(0, end - start))
                self._drop(length)
                t = self._find(ifd, tag)
        if t.size > 4:
            self._wipe(t.data_offset, t.size)
        self._drop(t)

        if self._get("H", t.ifd_offset)[0] == 0:
            self._unlink(ifd)

    def _drop(self, t: _Tag) -> None:
        """Nimmt den Eintrag aus der Tabelle und rückt die folgenden nach."""
        (count,) = self._get("H", t.ifd_offset)
        end = t.ifd_offset + 2 + 12 * count + 4
        tail = bytes(self._buf[t.offset + 12:end])
        self._buf[t.offset:t.offset + len(tail)] = tail
        self._wipe(t.offset + len(tail), 12)
        self._put("H", t.ifd_offset, count - 1)

    def _unlink(self, ifd: str) -> None:
        if ifd == "Vorschau":
            (first,) = self._get("I", 4)
            (count,) = self._get("H", first)
            self._put("I", first + 2 + 12 * count, 0)
            return
        for t in self._tags():
            if _SUB_IFDS.get(t.tag) == ifd:
                self._drop(t)
                if self._get("H", t.ifd_offset)[0] == 0:
                    self._unlink(t.ifd)
                return

    def _replace(self, ifd: str, tag: int, new: str) -> None:
        t = self._find(ifd, tag)
        if t is None:
            return
        data = (new + "\0").encode("utf-16-le" if tag in _XP_TAGS else "utf-8")
        capacity = max(t.size, 4)
        self._wipe(t.data_offset, t.size)
        if len(data) <= 4:
            offset = t.offset + 8
            self._wipe(offset, 4)
        elif t.size > 4 and len(data) <= capacity:
            offset = t.data_offset
        else:
            if len(self._buf) % 2:
                self._buf.append(0)
            offset = len(self._buf)
            self._buf += bytes(len(data))
        self._buf[offset:offset + len(data)] = data
        self._put("I", t.offset + 4, len(data))
        if len(data) > 4:
            self._put("I", t.offset + 8, offset)
