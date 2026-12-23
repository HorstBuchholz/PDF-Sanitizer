"""Erkennt Zusätze, die Programme außerhalb des PDF-Standards hinterlassen.

Leser müssen unbekannte Schlüssel ignorieren (ISO 32000), daher ändert ihr Entfernen
die Darstellung nicht.
"""

import re

from pikepdf import Dictionary, Name, Stream

# Spuren des Editors Infix (Hersteller Iceni Technology)
_INFIX_KEY = re.compile(r"^/(ICUID$|ICN|Iceni|Infix)")
_INFIX_CONTEXT = {"/Margins", "/Overset", "/GIDArray", "/FIDArray", "/Para"}
_INFIX_TEXT = re.compile(r"infix|iceni|\bICN(?=[A-Z])", re.I)


def _keys(text: str) -> set[str]:
    return {"/" + k for k in text.split()}


_STREAM = _keys("Length Filter DecodeParms F FFilter FDecodeParms DL")
_CATALOG = _keys(
    "Type Version Extensions Pages PageLabels Names Dests ViewerPreferences PageLayout PageMode "
    "Outlines Threads OpenAction AA URI AcroForm Metadata StructTreeRoot MarkInfo Lang SpiderInfo "
    "OutputIntents PieceInfo OCProperties Perms Legal Requirements Collection NeedsRendering DSS "
    "AF DPartRoot LastModified")
_PAGE = _keys(
    "Type Parent LastModified Resources MediaBox CropBox BleedBox TrimBox ArtBox BoxColorInfo "
    "Contents Rotate Group Thumb B Dur Trans Annots AA Metadata PieceInfo StructParents ID PZ "
    "SeparationInfo Tabs TemplateInstantiated PresSteps UserUnit VP AF OutputIntents DPart")
_PAGES = _keys("Type Parent Kids Count Resources MediaBox CropBox Rotate")
_RESOURCES = _keys("ExtGState ColorSpace Pattern Shading XObject Font ProcSet Properties")
_FONT = _keys(
    "Type Subtype Name BaseFont FirstChar LastChar Widths FontDescriptor Encoding ToUnicode "
    "FontBBox FontMatrix CharProcs Resources DescendantFonts CIDSystemInfo DW W DW2 W2 CIDToGIDMap")
_DESCRIPTOR = _keys(
    "Type FontName FontFamily FontStretch FontWeight Flags FontBBox ItalicAngle Ascent Descent "
    "Leading CapHeight XHeight StemV StemH AvgWidth MaxWidth MissingWidth FontFile FontFile2 "
    "FontFile3 CharSet Style Lang FD CIDSet")
_FORM = _STREAM | _keys(
    "Type Subtype Subtype2 PS FormType BBox Matrix Resources Group Ref Metadata PieceInfo "
    "LastModified StructParent StructParents OPI OC Name AF Measure PtData")
_IMAGE = _STREAM | _keys(
    "Type Subtype Width Height ColorSpace BitsPerComponent Intent ImageMask Mask Decode "
    "Interpolate Alternates SMask SMaskInData Matte Name StructParent ID OPI Metadata OC AF "
    "Measure PtData")
_ANNOTATION = _keys(
    "Type Subtype Rect Contents P NM M F AP AS Border C StructParent OC AF ca CA BM Lang T Popup "
    "RC CreationDate IRT Subj RT IT ExData A Dest H PA QuadPoints BS BE IC L LE LL LLE LLO Cap CP "
    "Measure CO Vertices InkList Path Open Name State StateModel DA DR Q DS CL RD FS Sound Movie "
    "MK Sy OverlayText RO Repeat AA Parent Kids FT Ff V DV TU TM TI TS I MaxLen Opt Lock SV Rotate "
    "FixedPrint RichMediaSettings RichMediaContent 3DD 3DV 3DA 3DI 3DB 3DU GEO")


def _standard_keys(obj) -> set[str] | None:
    kind, subtype = obj.get("/Type"), obj.get("/Subtype")
    if isinstance(obj, Stream):
        return _FORM if subtype == Name.Form else _IMAGE if subtype == Name.Image else None
    if "/Rect" in obj and isinstance(subtype, Name):
        return _ANNOTATION
    if not isinstance(kind, Name):
        return None
    return {"/Catalog": _CATALOG, "/Page": _PAGE, "/Pages": _PAGES, "/Font": _FONT,
            "/FontDescriptor": _DESCRIPTOR}.get(str(kind))


def foreign_keys(obj) -> list[str]:
    """Schlüssel, die der Standard an dieser Stelle nicht kennt."""
    allowed = _standard_keys(obj)
    return sorted(k for k in obj.keys()
                  if _INFIX_KEY.match(k) or (allowed is not None and k not in allowed))


def foreign_resource_keys(resources: Dictionary) -> list[str]:
    return sorted(set(resources.keys()) - _RESOURCES)


def key_label(key: str) -> str:
    is_infix = _INFIX_KEY.match(key) or key in _INFIX_CONTEXT
    return f"Infix: {key[1:]}" if is_infix else f"Zusatz: {key[1:]}"


def mentions_infix(text: str) -> bool:
    return bool(_INFIX_TEXT.search(text))
