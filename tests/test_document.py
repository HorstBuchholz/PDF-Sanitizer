import io
import random

import pikepdf
import pytest
from conftest import all_bytes, make_jpeg
from pikepdf import Dictionary, Name
from PIL import Image

from pdf_sanitizer import PdfDocument
from pdf_sanitizer.__main__ import main
from pdf_sanitizer.document import pdf_date_to_iso, to_pdf_date
from pdf_sanitizer.images import ImageError, JpegMetadata


def find(doc, value, source=None):
    return next(e for e in doc.entries() if e.value == value and source in (None, e.source))


def edit(path, action):
    target = path.with_name("neu.pdf")
    with PdfDocument(path) as doc:
        action(doc)
        doc.save(target)
    return target


def pixels(path):
    with pikepdf.open(path) as pdf:
        raw = pdf.pages[0].Resources.XObject.Im0.read_raw_bytes()
    return Image.open(io.BytesIO(raw)).tobytes()


def test_finds_every_source(sample):
    with PdfDocument(sample) as doc:
        found = {e.value for e in doc.entries()}
        ids = [e.id for e in doc.entries()]
    assert len(ids) == len(set(ids))
    for name in ("Autor", "Titel", "Producer", "Firma", "Toolkit", "Tool", "Eins", "Zwei", "Agent",
                 "Aktion", "Kamera", "Fotograf", "Kommentar", "Verfasser", "Beschreibung"):
        assert f"GEHEIM-{name}" in found
    assert "2024-05-06T07:08:09+02:00" in found
    assert "liste.txt" in found
    assert "52, 31, 12" in found
    assert "Feldname" not in found  # Formularfelder sind Inhalt


def test_order_is_stable(sample):
    with PdfDocument(sample) as doc:
        assert [e.name for e in doc.entries()][:6] == [
            "Titel", "Autor", "PDF erzeugt mit", "Erstellt am", "Überfüllung", "Firma"]


def test_delete_all_leaves_nothing_behind(sample):
    target = edit(sample, PdfDocument.delete_all)
    content = all_bytes(target)
    assert b"GEHEIM" not in content
    assert b"2024" not in content
    with PdfDocument(target) as doc:
        rest = {(e.name.split(" (")[0], e.source) for e in doc.entries()}
    assert rest == {("Dateikennung", "Dokument"), ("Dateiname", "Anhang")}
    assert pixels(target) == pixels(sample)


def test_every_entry_can_be_deleted_alone(sample):
    with PdfDocument(sample) as doc:
        entries = doc.entries()
    for entry in entries:
        if not entry.can_delete:
            continue
        with PdfDocument(sample) as doc:
            before = sorted(e.value for e in doc.entries())
            doc.delete(entry.id)
            after = sorted(e.value for e in doc.entries())
        before.remove(entry.value)
        assert after == before or entry.source == "Programmdaten", entry


def test_every_entry_can_be_replaced_alone(sample):
    with PdfDocument(sample) as doc:
        entries = [e for e in doc.entries() if e.source != "Dokument"]
    replaceable = [e for e in entries if e.can_replace]
    assert len(replaceable) > 20
    for entry in replaceable:
        for new in ("2020-02-03T04:05:06", "Ä" if entry.value[:2] != "20" else "2019-01-01T00:00:00"):
            target = edit(sample, lambda doc: doc.replace(entry.id, new))
            with PdfDocument(target) as doc:
                found = sorted(e.value for e in doc.entries() if e.source != "Dokument")
            expected = [e.value for e in entries]
            expected.remove(entry.value)
            assert found == sorted([*expected, new]), entry
            assert pixels(target) == pixels(sample)


def test_app_leaves_no_trace_of_itself(sample):
    for action in (PdfDocument.delete_all, lambda d: d.replace("Info:/Author", "Neu")):
        content = all_bytes(edit(sample, action)).lower()
        for name in (b"sanitizer", b"pikepdf", b"qpdf", b"%\xbf\xf7\xa2\xfe"):
            assert name not in content


def test_untouched_metadata_stays_identical(sample):
    target = edit(sample, lambda d: d.replace("Info:/Author", "Neu"))
    with pikepdf.open(sample) as a, pikepdf.open(target) as b:
        assert b.trailer.Info.Producer == a.trailer.Info.Producer
        assert b.Root.Metadata.read_bytes() == a.Root.Metadata.read_bytes()


def test_old_revisions_are_dropped(sample):
    """Ein inkrementell geändertes PDF enthält die alte Fassung noch als Rohdaten."""
    old = sample.read_bytes()
    with pikepdf.open(sample) as pdf:
        info_id = pdf.trailer.Info.objgen[0]
        root_id, size = pdf.Root.objgen[0], int(pdf.trailer.Size)
    prev = int(old.rsplit(b"startxref", 1)[1].split()[0])
    new_obj = f"\n{info_id} 0 obj\n<< /Author (Neu) >>\nendobj\n".encode()
    xref = len(old) + len(new_obj)
    update = new_obj + (
        f"xref\n{info_id} 1\n{len(old) + 1:010d} 00000 n \ntrailer\n"
        f"<< /Size {size} /Root {root_id} 0 R /Info {info_id} 0 R /Prev {prev} >>\n"
        f"startxref\n{xref}\n%%EOF\n").encode()
    sample.write_bytes(old + update)
    assert b"GEHEIM-Autor" in sample.read_bytes()
    target = edit(sample, lambda d: None)
    with PdfDocument(target) as doc:
        assert find(doc, "Neu", "Dokumentinfo")
    assert b"GEHEIM-Autor" not in all_bytes(target)


def test_attachment_is_renamed_everywhere(sample):
    def rename(doc):
        for name in ("Dateiname", "Dateiname (alte Schreibweise)"):
            doc.replace(next(e.id for e in doc.entries() if e.name == name), "neu.txt")

    target = edit(sample, rename)
    assert b"liste.txt" not in all_bytes(target)
    with pikepdf.open(target) as pdf:
        assert pdf.attachments["neu.txt"].get_file().read_bytes() == b"inhalt"


def test_encrypted_file_stays_encrypted(sample):
    locked = sample.with_name("geschuetzt.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(owner="chef", user="nutzer"))
    with pytest.raises(pikepdf.PasswordError):
        PdfDocument(locked)
    target = sample.with_name("neu.pdf")
    with PdfDocument(locked, "nutzer") as doc:
        doc.delete_all()
        doc.save(target)
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(target)
    assert b"GEHEIM" not in all_bytes(target, "nutzer")


def test_signature_is_reported(sample):
    signed = sample.with_name("signiert.pdf")
    with pikepdf.open(sample) as pdf:
        assert not PdfDocument(sample).is_signed
        pdf.Root.AcroForm.Fields.append(pdf.make_indirect(Dictionary(
            FT=Name.Sig, T="Sig1", V=Dictionary(
                Type=Name.Sig, Contents=b"x", ByteRange=[0, 1, 2, 3], Name="GEHEIM-Name"))))
        pdf.save(signed)
    with PdfDocument(signed) as doc:
        assert doc.is_signed
        assert find(doc, "GEHEIM-Name", "Signatur")


def test_original_is_never_overwritten(sample):
    before = sample.read_bytes()
    with PdfDocument(sample) as doc:
        doc.delete_all()
        with pytest.raises(ValueError):
            doc.save(sample)
    assert sample.read_bytes() == before
    assert [p.name for p in sample.parent.iterdir()] == [sample.name]


def test_broken_xmp_can_be_removed(sample):
    broken = sample.with_name("kaputt.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.Root.Metadata = pdf.make_stream(b"<kein xml GEHEIM-XMP")
        pdf.save(broken, fix_metadata_version=False)
    target = edit(broken, lambda d: d.delete("Root:XMP"))
    assert b"GEHEIM-XMP" not in all_bytes(target)


def test_unreadable_image_is_not_hidden(sample):
    odd = sample.with_name("bild.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.pages[0].Resources.XObject.Im0.write(b"kein bild", filter=Name.DCTDecode)
        pdf.save(odd)
    with PdfDocument(odd) as doc:
        entry = next(e for e in doc.entries() if e.name == "Bild nicht prüfbar")
    assert not entry.can_delete and not entry.can_replace


@pytest.mark.parametrize("iso, pdf", [
    ("2024-05-06T07:08:09+02:00", "D:20240506070809+02'00'"),
    ("2024-05-06T07:08:09Z", "D:20240506070809+00'00'"),
    ("2024-05-06", "D:20240506000000"),
])
def test_dates(iso, pdf):
    assert to_pdf_date(iso) == pdf
    assert pdf_date_to_iso("D:20240506070809+02'00'") == "2024-05-06T07:08:09+02:00"
    assert pdf_date_to_iso("D:20261223134537Z'") == "2026-12-23T13:45:37Z"  # LibreOffice
    with pytest.raises(ValueError):
        to_pdf_date("gestern")


def test_command_line(sample, capsys):
    assert main([str(sample)]) == 0
    assert "GEHEIM-Autor" in capsys.readouterr().out
    assert main([str(sample), "--loeschen", "Info:/Title", "--ersetzen", "Info:/Author", "Neu"]) == 0
    with PdfDocument(sample.with_name("beispiel_bereinigt.pdf")) as doc:
        assert find(doc, "Neu", "Dokumentinfo")
        assert "Info:/Title" not in {e.id for e in doc.entries()}
    assert main([str(sample), "--loeschen", "gibt es nicht"]) == 1


@pytest.mark.parametrize("endian", ["<", ">"])
def test_exif_stays_readable_for_other_programs(endian):
    exif = Image.Exif()
    exif.endian = endian
    exif[0x010F], exif[0x0110], exif[0x013B] = "Kamera", "Modell X", "Fotograf"
    exif.get_ifd(0x8769)[0x9003] = "2024:05:06 07:08:09"
    exif.get_ifd(0x8825)[2] = (52.0, 31.0, 12.0)
    buf = io.BytesIO()
    Image.new("RGB", (20, 20)).save(buf, "JPEG", exif=exif)
    meta = JpegMetadata(buf.getvalue())
    fields = {f.name.split(": ")[1]: f for f in meta.fields()}
    fields["Make"].delete()
    fields["GPSLatitude"].delete()
    fields["Artist"].replace("Ein deutlich laengerer Name")
    result = Image.open(io.BytesIO(meta.to_bytes())).getexif()
    assert 0x010F not in result and 0x8825 not in result
    assert result[0x0110] == "Modell X"
    assert result[0x013B] == "Ein deutlich laengerer Name"
    assert result.get_ifd(0x8769)[0x9003] == "2024:05:06 07:08:09"


def test_damaged_images_fail_cleanly():
    base, rng = make_jpeg(), random.Random(1)
    for _ in range(2000):
        data = bytearray(base)
        for _ in range(4):
            data[rng.randrange(min(len(data), 4500))] = rng.randrange(256)
        try:
            meta = JpegMetadata(bytes(data))
        except ImageError:
            continue
        for f in meta.fields():
            f.delete()
        meta.to_bytes()
