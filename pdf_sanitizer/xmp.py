"""Liest und ändert XMP-Pakete auf der Ebene einzelner Werte."""

from lxml import etree

from .fields import Field

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XML = "http://www.w3.org/XML/1998/namespace"
META = "adobe:ns:meta/"

_CONTAINERS = {f"{{{RDF}}}{n}" for n in ("Bag", "Seq", "Alt")}
_LI = f"{{{RDF}}}li"
_DESCRIPTION = f"{{{RDF}}}Description"
_RDF_ROOT = f"{{{RDF}}}RDF"
# Steuern nur die Struktur und tragen selbst keine Information über das Dokument.
_STRUCTURAL_ATTRS = {f"{{{RDF}}}parseType", f"{{{RDF}}}datatype", f"{{{XML}}}lang"}


class XmpError(ValueError):
    """Das Paket ist kein lesbares XMP."""


class XmpPacket:
    def __init__(self, data: bytes):
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        try:
            self._root = etree.fromstring(data.strip(b"\0 \t\r\n"), parser)
        except (etree.XMLSyntaxError, ValueError) as exc:
            raise XmpError(str(exc)) from exc
        if self._root.tag != _RDF_ROOT and self._root.find(f".//{_RDF_ROOT}") is None:
            raise XmpError("kein RDF-Element")

    def fields(self) -> list[Field]:
        result: list[Field] = []
        self._visit(self._root, "", result)
        counts: dict[str, int] = {}
        for field in result:
            n = counts[field.key] = counts.get(field.key, 0) + 1
            if n > 1:
                field.key += f"#{n}"
        return result

    def to_bytes(self) -> bytes | None:
        """Das Paket ohne Reste gelöschter Einträge, oder None, wenn es leer ist."""
        if not self.fields():
            return None
        etree.cleanup_namespaces(self._root)
        body = etree.tostring(self._root, encoding="utf-8", with_tail=False)
        return (
            b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            + body
            + b'\n<?xpacket end="w"?>'
        )

    def _name(self, elem, tag: str) -> str:
        q = etree.QName(tag)
        prefix = next((p for p, uri in elem.nsmap.items() if uri == q.namespace and p), None)
        if q.namespace == XML:
            prefix = "xml"
        return f"{prefix}:{q.localname}" if prefix else q.localname

    def _visit(self, elem, path: str, out: list[Field]) -> None:
        if not isinstance(elem.tag, str):  # Kommentar oder Verarbeitungsanweisung
            out.append(self._element_field(elem, f"{path}/Kommentar".lstrip("/")))
            return

        for attr, value in elem.attrib.items():
            if attr in _STRUCTURAL_ATTRS:
                continue
            if attr == f"{{{RDF}}}about" and not value:
                continue
            name = f"{path}/{self._name(elem, attr)}".lstrip("/")
            out.append(self._attr_field(elem, attr, name, value))

        structural = elem.tag in _CONTAINERS or elem.tag in (
            _RDF_ROOT, _DESCRIPTION, f"{{{META}}}xmpmeta", f"{{{META}}}xapmeta")
        position = 0
        for child in elem:
            child_path = path
            if child.tag == _LI:
                position += 1
                lang = child.get(f"{{{XML}}}lang")
                child_path = f"{path}[{lang or position}]"
            elif isinstance(child.tag, str) and child.tag not in _CONTAINERS and child.tag not in (
                    _RDF_ROOT, _DESCRIPTION):
                child_path = f"{path}/{self._name(child, child.tag)}".lstrip("/")
            self._visit(child, child_path, out)

        text = (elem.text or "").strip()
        has_children = len(elem) > 0
        has_value_attr = any(a not in _STRUCTURAL_ATTRS for a in elem.attrib)
        if not structural and (text or not (has_children or has_value_attr)):
            out.append(self._element_field(elem, path or self._name(elem, elem.tag)))

    def _attr_field(self, elem, attr: str, name: str, value: str) -> Field:
        def delete() -> None:
            if attr in elem.attrib:
                del elem.attrib[attr]
                self._prune(elem)

        def replace(new: str) -> None:
            elem.set(attr, new)

        return Field(name, name, value, delete, replace)

    def _element_field(self, elem, name: str) -> Field:
        def delete() -> None:
            if isinstance(elem.tag, str):
                elem.text = None
                self._prune(elem, force=len(elem) == 0)
            else:
                self._remove(elem)

        def replace(new: str) -> None:
            elem.text = new

        return Field(name, name, (elem.text or "").strip(), delete, replace)

    @staticmethod
    def _remove(elem):
        parent = elem.getparent()
        if parent is not None:
            parent.remove(elem)  # der Tail besteht in XMP nur aus Leerraum
        return parent

    def _prune(self, elem, force: bool = False) -> None:
        """Entfernt ein leeres Element und alle dadurch leer werdenden Eltern."""
        while elem is not None and elem.tag != _RDF_ROOT and elem is not self._root:
            carries_data = any(
                a not in _STRUCTURAL_ATTRS and not (a == f"{{{RDF}}}about" and not v)
                for a, v in elem.attrib.items())
            if not force and (len(elem) or (elem.text or "").strip() or carries_data):
                return
            elem = self._remove(elem)
            force = False
