import pikepdf
import pytest
from conftest import all_bytes
from pikepdf import Array, Dictionary, Name

from pdf_sanitizer import PdfDocument
from pdf_sanitizer.content import ContentError, edit_marks, find_marks

# Ausschnitt aus einem echten, mit Infix bearbeiteten PDF.
ICENI = b"""BT /F1 1 Tf
8 0 0 8 184 351.894 Tm
[<003e000900110017>] TJ

/IceniFontSize <</v 0>> DP

8 0 0 8 199.488 351.894 Tm
-0.28 Tc
[<0016> -245 <0017> -280 <0015>
-272 <0005> -271 <0017>] TJ
ET
"""


def clean(data, known=(), properties=None):
    return edit_marks(data, [(m, None) for m in find_marks(data, known, properties)])


def test_iceni_mark_is_removed_and_text_untouched():
    (mark,) = find_marks(ICENI, (), None)
    assert (mark.tag, mark.text) == ("/IceniFontSize", "/IceniFontSize <</v 0>>")
    assert clean(ICENI) == ICENI.replace(b"/IceniFontSize <</v 0>> DP\n\n", b"")


@pytest.mark.parametrize("before, after", [
    (b"q/X MP Q", b"q Q"),
    (b"(a)Tj/X<</a[1 2]/b<</c(>>)>>>>DP(b)Tj", b"(a)Tj (b)Tj"),
    (b"/Fremd BMC (Text) Tj EMC", b"(Text) Tj "),
    (b"/Fremd <</a 1>> BDC /P <</MCID 0>> BDC (T) Tj EMC EMC", b"/P <</MCID 0>> BDC (T) Tj EMC "),
    (b"q % Kommentar\nQ", b"q Q"),
])
def test_removal(before, after):
    assert clean(before) == after


@pytest.mark.parametrize("data", [
    b"/P <</MCID 3>> BDC (T) Tj EMC", b"/OC /MC0 BDC (T) Tj EMC", b"/Tx BMC (T) Tj EMC",
    b"/Eigene <</MCID 1>> BDC (T) Tj EMC", b"/Rolle BMC (T) Tj EMC",
    b"(/X MP % kein Kommentar \\) (x)) Tj", b"<</X 1>> pop [/X (DP)] pop",
    b"/Fremd BMC (T) Tj",  # Ende fehlt
    b"BI /W 1 /H 1 /BPC 8 /CS /G ID /X MP %\xff EI Q",
])
def test_everything_else_stays(data):
    assert find_marks(data, {"/Rolle"}, None) == []


@pytest.mark.parametrize("before, new, after", [
    (b"q /X <</v 0>> DP Q", "/Y <</v 1>>", b"q /Y <</v 1>> DP Q"),
    (b"q /X <</v 0>> DP Q", "/Y", b"q /Y MP Q"),
    (b"/X BMC (T) Tj EMC", "/Y <</a (b)>>", b"/Y <</a (b)>> BDC (T) Tj EMC"),
    (b"q % alt\nQ", "neu", b"q % neu\nQ"),
])
def test_replacement(before, new, after):
    (mark,) = find_marks(before, (), None)
    assert edit_marks(before, [(mark, new)]) == after


@pytest.mark.parametrize("new", ["", "Text", "/X DP /Y", "/X <</v 0>", "/X (a) Tj /Y", "/X % y", "/X 1", "/€"])
def test_invalid_replacement_is_refused(new):
    (mark,) = find_marks(b"q /X MP Q", (), None)
    with pytest.raises(ValueError):
        edit_marks(b"q /X MP Q", [(mark, new)])


def test_unclear_content_is_not_touched():
    with pytest.raises(ContentError):
        find_marks(b"(offen /X MP", (), None)


@pytest.fixture
def marked(sample):
    path = sample.with_name("marken.pdf")
    with pikepdf.open(sample) as pdf:
        first = pdf.pages[0].obj
        first.Resources.Font = Dictionary(F1=Dictionary(
            Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
        # Marke und Befehl über zwei Teilstreams verteilt
        first.Contents = Array([
            pdf.make_stream(b"q /Im0 Do Q BT /F1 12 Tf 20 150 Td (Hallo) Tj ET /IceniFontSize"),
            pdf.make_stream(b"<</v 7>> DP /PlacedPDF /MC0 BDC q Q EMC /OC /MC1 BDC q Q EMC")])
        first.Resources.Properties = Dictionary(
            MC0=Dictionary(Quelle="GEHEIM-Ablage"), MC1=Dictionary(Type=Name.OCG, Name="Ebene"))
        form = pdf.make_stream(b"/IceniFontSize <</v 7>> DP 0 0 5 5 re f", Type=Name.XObject,
                               Subtype=Name.Form, BBox=[0, 0, 9, 9])
        second = pdf.add_blank_page(page_size=(100, 100)).obj
        second.Resources = Dictionary(XObject=Dictionary(Fm=form))
        second.Contents = pdf.make_stream(b"/Fm Do")
        pdf.save(path)
    return path


def test_marks_are_grouped_and_deleted_in_the_whole_document(marked, tmp_path):
    with PdfDocument(marked) as doc:
        found = [(e.name, e.value, e.location) for e in doc.entries() if e.source == "Seiteninhalt"]
        assert found == [("Marke IceniFontSize", "/IceniFontSize <</v 7>>", "2 Seiten, 2×"),
                         ("Marke PlacedPDF", "/PlacedPDF /MC0", "Seite 1")]
        doc.delete("Inhalt:/IceniFontSize <</v 7>>")
        assert [e.name for e in doc.entries() if e.source == "Seiteninhalt"] == ["Marke PlacedPDF"]
        doc.delete("Inhalt:/PlacedPDF /MC0")
        doc.save(tmp_path / "neu.pdf")
    content = all_bytes(tmp_path / "neu.pdf")
    for gone in (b"Iceni", b"PlacedPDF", b"GEHEIM-Ablage"):
        assert gone not in content
    with pikepdf.open(tmp_path / "neu.pdf") as pdf:
        page = pdf.pages[0]
        assert list(page.obj.Resources.Properties.keys()) == ["/MC1"]
        assert page.obj.Contents.read_bytes().split() == (
            b"q /Im0 Do Q BT /F1 12 Tf 20 150 Td (Hallo) Tj ET q Q /OC /MC1 BDC q Q EMC").split()


def test_marks_can_be_replaced(marked, tmp_path):
    with PdfDocument(marked) as doc:
        with pytest.raises(ValueError):
            doc.replace("Inhalt:/IceniFontSize <</v 7>>", "ohne Schrägstrich")
        doc.replace("Inhalt:/IceniFontSize <</v 7>>", "/Neutral <</v 1>>")
        doc.save(tmp_path / "neu.pdf")
    assert b"Iceni" not in all_bytes(tmp_path / "neu.pdf")
    with PdfDocument(tmp_path / "neu.pdf") as doc:
        entry = next(e for e in doc.entries() if e.value == "/Neutral <</v 1>>")
        assert entry.location == "2 Seiten, 2×"


def test_delete_all_includes_marks(marked, tmp_path):
    with PdfDocument(marked) as doc:
        doc.delete_all()
        doc.save(tmp_path / "neu.pdf")
    content = all_bytes(tmp_path / "neu.pdf")
    assert b"Iceni" not in content and b"GEHEIM" not in content


def test_unreadable_content_is_reported(sample):
    path = sample.with_name("kaputt.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.pages[0].obj.Contents = pdf.make_stream(b"/X MP (offen")
        pdf.save(path)
    with PdfDocument(path) as doc:
        entry = next(e for e in doc.entries() if e.source == "Seiteninhalt")
    assert entry.name == "Inhalt nicht prüfbar" and not entry.can_delete
