"""Nachbau der Spuren, die Infix Pro 7.5.1 in echten Dateien hinterlassen hat."""

import pikepdf
import pytest
from conftest import all_bytes
from pikepdf import Array, Dictionary, Name, String

from pdf_sanitizer import PdfDocument


@pytest.fixture
def infix(sample):
    path = sample.with_name("infix.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.trailer.Info.Creator = String("Adobe InDesign 15.1 (Macintosh)(Infix Pro)")
        pdf.trailer.Info.ICNAppName = String("Infix Pro")
        pdf.Root.Infix = Dictionary(
            Changes=[Dictionary(ModDate="D:20250102030405", Pages="1", User="GEHEIM-M")],
            GridSpacing=72, NamedStyles=Dictionary(Para=[Dictionary(Name=Name.PStyle1)]))
        page = pdf.pages[0].obj
        page.Margins = Array([0, 0, 0, 0])
        page.Overset = False
        page.GIDArray = Array([1, 2])
        page.Thumb = pdf.make_stream(b"\0" * 4, Width=2, Height=2, BitsPerComponent=8,
                                     ColorSpace=Name.DeviceGray)
        page.Resources.Para = Dictionary({"/Para1-0": Dictionary(CI=1)})
        font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1,
                                            BaseFont=Name.Helvetica, ICUID="abcdefghijklmnopqrs"))
        page.Resources.Font = Dictionary(F1=font)
        page.Resources.XObject.Im0.ICUID = String("ABCDEFGHIJKLMNOPQRS")
        page.Resources.XObject.Im0["/PTEX.FileName"] = String("/Users/GEHEIM/bild.pdf")
        pdf.save(path)
    return path


def test_all_traces_are_found(infix):
    with PdfDocument(infix) as doc:
        entries = {e.name: e for e in doc.entries() if e.is_trace}
    assert {"Erstellt mit", "ICNAppName", "Infix: Infix", "Infix: ICUID", "Infix: Margins",
            "Infix: Overset", "Infix: GIDArray", "Infix: Para", "Gespeichertes Seitenbild",
            "Zusatz: PTEX.FileName", "Infix: Infix/Changes[1]/User",
            "Infix: Infix/Changes[1]/ModDate"} <= set(entries)
    assert entries["Infix: ICUID"].location == "Seite 1, 2×"
    assert entries["Infix: Infix/Changes[1]/User"].value == "GEHEIM-M"
    assert "Autor" not in entries


def test_traces_can_be_deleted_together(infix, tmp_path):
    with PdfDocument(infix) as doc:
        doc.delete(*[e.id for e in doc.entries() if e.is_trace and e.can_delete])
        assert "Info:/Author" in {e.id for e in doc.entries()}
        doc.save(tmp_path / "neu.pdf")
    content = all_bytes(tmp_path / "neu.pdf")
    for gone in (b"Infix", b"ICUID", b"ICNApp", b"GEHEIM-M", b"/Margins", b"/Overset", b"/Thumb",
                 b"/GIDArray", b"/Para1", b"PTEX"):
        assert gone not in content
    with pikepdf.open(tmp_path / "neu.pdf") as pdf:
        assert pdf.pages[0].obj.Resources.Font.F1.BaseFont == Name.Helvetica


def test_user_in_change_log_can_be_replaced(infix, tmp_path):
    with PdfDocument(infix) as doc:
        entry = next(e for e in doc.entries() if e.value == "GEHEIM-M")
        doc.replace(entry.id, "X")
        doc.replace("Spur:/ICUID", "gleich")
        doc.save(tmp_path / "neu.pdf")
    with pikepdf.open(tmp_path / "neu.pdf") as pdf:
        assert pdf.Root.Infix.Changes[0].User == "X"
        assert pdf.pages[0].obj.Resources.XObject.Im0.ICUID == "gleich"


def test_ordinary_document_has_no_foreign_keys(sample):
    with PdfDocument(sample) as doc:
        assert [e.name for e in doc.entries() if e.source == "Programmspur"] == []
