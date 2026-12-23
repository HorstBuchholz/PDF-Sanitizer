"""Findet, ändert und entfernt programmspezifische Marken und Kommentare im Seiteninhalt.

Bearbeitungsprogramme hinterlassen zwischen den Zeichenbefehlen unsichtbare Marken wie
`/IceniFontSize <</v 0>> DP`. Angefasst werden genau diese Bytes, alles andere bleibt gleich.
"""

import re
from collections.abc import Container
from dataclasses import dataclass, field

import pikepdf

COMMENT = "%"

_WS = rb"\0\t\n\f\r "
_WS_BYTES = b"\0\t\n\f\r "
_NAME = rb"/[^" + _WS + rb"()<>\[\]{}/%]*"
_TOKEN = re.compile(
    rb"(?P<ws>[" + _WS + rb"]+)|(?P<comment>%[^\r\n]*)|(?P<open><<|\[)|(?P<close>>>|\])"
    rb"|(?P<hex><[0-9A-Fa-f" + _WS + rb"]*>)|(?P<name>" + _NAME + rb")|(?P<string>\()"
    rb"|(?P<word>[^" + _WS + rb"()<>\[\]{}/%]+)")
_PAREN = re.compile(rb"[()]|\\.", re.S)
_NUMBER = re.compile(rb"[+-]*[0-9.][0-9.+-]*$")
_CANDIDATE = re.compile(rb"(" + _NAME + rb")[" + _WS + rb"]*(?=<<|/|(?:BMC|MP)\b)")
_POINT = re.compile(rb"\b[MD]P\b")
_EI = re.compile(rb"(?<=[" + _WS + rb"])EI(?=[" + _WS + rb"]|$)")
_EI_LOOSE = re.compile(rb"EI(?=[" + _WS + rb"]|$)")
_BINARY = re.compile(rb"[^\t\n\f\r -~]")

# Marken mit festgelegter Bedeutung: Struktur, Ebenen, Formularfelder, Schreibrichtung.
_STANDARD = {"/" + n for n in (
    "Artifact Span OC Tx ReversedChars Clip "
    "Document DocumentFragment Part Art Sect Div Aside BlockQuote Caption TOC TOCI Index "
    "NonStruct Private P H H1 H2 H3 H4 H5 H6 Title FENote Sub Em Strong L LI Lbl LBody Table TR "
    "TH TD THead TBody TFoot Quote Note Reference BibEntry Code Link Annot Ruby RB RT RP Warichu "
    "WT WP Figure Formula Form").split()}


class ContentError(ValueError):
    """Der Seiteninhalt lässt sich nicht sicher zerlegen."""


@dataclass
class Mark:
    tag: str  # Name der Marke oder COMMENT
    text: str  # Marke samt Daten, aber ohne Befehl; bei Kommentaren deren Text
    is_point: bool = False
    resource: str | None = None  # Name in /Resources /Properties
    spans: list[tuple[int, int]] = field(default_factory=list)
    instructions: list[int] = field(default_factory=list)


def find_marks(data: bytes, known_tags: Container[str], properties) -> list[Mark]:
    """Alle Marken, die weder zum Standard noch zur Dokumentstruktur gehören."""
    if b"%" not in data and not _POINT.search(data) and all(
            _decode(m[1]) in _STANDARD or _decode(m[1]) in known_tags
            for m in _CANDIDATE.finditer(data)):
        return []
    marks, count = _parse(data, known_tags, properties)
    if marks:
        instructions = _instructions(data)
        if len(instructions) != count or any(
                not re.search(rb"(MP|DP|BMC|BDC|EMC)\s*$", instructions[i])
                for m in marks for i in m.instructions):
            raise ContentError("Aufbau nicht eindeutig")
    return marks


def edit_marks(data: bytes, edits: list[tuple[Mark, str | None]]) -> bytes:
    """Ersetzt die Marken durch den neuen Text; None löscht sie."""
    expected: list[bytes | None] = list(_instructions(data))
    changes: list[tuple[int, int, bytes]] = []
    for mark, new in edits:
        if new is None:
            changes += [(start, end, b"") for start, end in mark.spans]
            for i in mark.instructions:
                expected[i] = None
        elif mark.tag == COMMENT:
            changes.append((*mark.spans[0], encode_comment(new)))
        else:
            code = encode_mark(new, mark.is_point)
            changes.append((*mark.spans[0], code))
            expected[mark.instructions[0]] = _instructions(code)[0]

    out = bytearray()
    pos = 0
    for start, end, code in sorted(changes):
        out += data[pos:start] + code
        if not code:
            if not out or out[-1] in _WS_BYTES:
                while end < len(data) and data[end] in _WS_BYTES:
                    end += 1
            elif end < len(data) and data[end] not in _WS_BYTES:
                out += b" "
        pos = end
    out += data[pos:]
    result = bytes(out)
    if _instructions(result) != [i for i in expected if i is not None]:
        raise ContentError("Die Marke ließ sich nicht sicher im Seiteninhalt ändern.")
    return result


def encode_mark(text: str, is_point: bool) -> bytes:
    """Prüft eine eingegebene Marke und ergänzt den passenden Befehl."""
    message = f"„{text}“ ist keine gültige Marke. Beispiel: /Name oder /Name <</v 0>>"
    try:
        raw = text.strip().encode("latin-1")
        for operator in (b"MP", b"DP") if is_point else (b"BMC", b"BDC"):
            code = raw + b" " + operator
            try:
                marks, count = _parse(code, (), None)
            except ContentError:
                continue
            if count == 1 and not any(m.tag == COMMENT for m in marks) and len(
                    _instructions(code)) == 1:
                return code
    except (UnicodeEncodeError, ContentError):
        pass
    raise ValueError(message)


def encode_comment(text: str) -> bytes:
    if "\n" in text or "\r" in text:
        raise ValueError("Der Kommentar darf keinen Zeilenumbruch enthalten.")
    try:
        return b"% " + text.encode("latin-1")
    except UnicodeEncodeError:
        raise ValueError("Der Kommentar enthält hier nicht darstellbare Zeichen.") from None


def _instructions(data: bytes) -> list[bytes]:
    """Unabhängige Zerlegung durch qpdf als Gegenprobe."""
    with pikepdf.new() as scratch:
        try:
            parsed = pikepdf.parse_content_stream(scratch.make_stream(data))
            return [pikepdf.unparse_content_stream([i]) for i in parsed]
        except (pikepdf.PdfError, pikepdf.PdfParsingError) as exc:
            raise ContentError(str(exc)) from exc


def _decode(name: bytes) -> str:
    raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), name)
    return raw.decode("utf-8", "replace")


def _parse(data: bytes, known: Container[str], properties) -> tuple[list[Mark], int]:
    marks: list[Mark] = []
    operands: list[tuple[str, int, int]] = []  # Art, Anfang, Ende
    open_marks: list[Mark | None] = []
    paired: list[Mark] = []
    balanced = True
    depth = count = pos = 0
    while pos < len(data):
        m = _TOKEN.match(data, pos)
        if m is None:
            raise ContentError("unerwartetes Zeichen")
        kind, start, pos = m.lastgroup, pos, m.end()
        if kind == "ws":
            continue
        if kind == "comment":
            text = m[0].lstrip(b"% ").decode("latin-1")
            marks.append(Mark(COMMENT, text, spans=[(start, pos)]))
            continue
        if kind == "string":
            pos = _string_end(data, pos)
        elif kind == "open":
            if depth == 0:
                operands.append(("container", start, pos))
            depth += 1
            continue
        elif kind == "close":
            depth -= 1
            if depth < 0:
                raise ContentError("Klammern passen nicht zusammen")
            if depth == 0:
                operands[-1] = ("container", operands[-1][1], pos)
            continue
        if depth:
            continue
        word = m[0]
        if kind != "word" or word in (b"true", b"false", b"null") or _NUMBER.match(word):
            operands.append((kind, start, pos))
            continue

        # Ab hier ist es ein Befehl mit den zuvor gesammelten Operanden.
        if word == b"BI":
            operands.clear()
            continue
        if word == b"ID":
            pos = _inline_image_end(data, pos)
        elif word in (b"MP", b"DP", b"BMC", b"BDC"):
            mark = _mark(data, word, operands, pos, count, known, properties)
            if word in (b"MP", b"DP"):
                if mark:
                    marks.append(mark)
            else:
                open_marks.append(mark)
        elif word == b"EMC":
            if not open_marks:
                balanced = False
            elif mark := open_marks.pop():
                mark.spans.append((start, pos))
                mark.instructions.append(count)
                paired.append(mark)
        operands.clear()
        count += 1
    if depth or operands:
        raise ContentError("unvollständiger Seiteninhalt")
    # Ohne saubere Paare ist unklar, welches Ende zu welcher Marke gehört.
    if balanced and not open_marks:
        marks += paired
    return marks, count


def _mark(data, word, operands, end, index, known, properties) -> Mark | None:
    expected = 1 if word in (b"MP", b"BMC") else 2
    if len(operands) != expected or operands[0][0] != "name":
        raise ContentError("ungewöhnliche Marke")
    tag = _decode(data[operands[0][1]:operands[0][2]])
    text = " ".join(data[operands[0][1]:operands[-1][2]].decode("latin-1").split())
    resource = None
    if expected == 2:
        kind, a, b = operands[1]
        raw = data[a:b]
        if kind != "name" and not raw.startswith(b"<<"):
            raise ContentError("ungewöhnliche Marke")
        if kind == "name":
            resource = _decode(raw)
            value = properties.get(resource) if properties is not None else None
            if isinstance(value, pikepdf.Dictionary) and "/MCID" in value:
                return None
        elif re.search(rb"/MCID\b", raw):
            return None
    is_point = word in (b"MP", b"DP")
    if not is_point and (tag in _STANDARD or tag in known):
        return None
    return Mark(tag, text, is_point, resource, [(operands[0][1], end)], [index])


def _string_end(data: bytes, pos: int) -> int:
    depth = 1
    for m in _PAREN.finditer(data, pos):
        if m[0] == b"(":
            depth += 1
        elif m[0] == b")":
            depth -= 1
            if depth == 0:
                return m.end()
    raise ContentError("Text ohne Ende")


def _inline_image_end(data: bytes, pos: int) -> int:
    for pattern in (_EI, _EI_LOOSE):
        for m in pattern.finditer(data, pos + 1):
            if not _BINARY.search(data[m.end():m.end() + 20]):
                return m.end()
    raise ContentError("Bild ohne Ende")
