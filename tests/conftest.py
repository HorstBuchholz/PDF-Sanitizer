import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String
from PIL import Image

XMP = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="GEHEIM-Toolkit">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreatorTool="GEHEIM-Tool">
   <dc:creator><rdf:Seq><rdf:li>GEHEIM-Eins</rdf:li><rdf:li>GEHEIM-Zwei</rdf:li></rdf:Seq></dc:creator>
   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">GEHEIM-Titel</rdf:li></rdf:Alt></dc:title>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"
    xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#">
   <xmpMM:History><rdf:Seq>
     <rdf:li rdf:parseType="Resource"><stEvt:softwareAgent>GEHEIM-Agent</stEvt:softwareAgent></rdf:li>
     <rdf:li stEvt:action="GEHEIM-Aktion"/>
   </rdf:Seq></xmpMM:History>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>""".encode()


def make_jpeg() -> bytes:
    img = Image.effect_noise((48, 32), 60).convert("RGB")
    exif = Image.Exif()
    exif[0x010F] = "GEHEIM-Kamera"
    exif[0x0112] = 1
    exif[0x013B] = "GEHEIM-Fotograf"
    exif.get_ifd(0x8769)[0x9003] = "2024:05:06 07:08:09"
    exif.get_ifd(0x8825)[1] = "N"
    exif.get_ifd(0x8825)[2] = (52.0, 31.0, 12.0)
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif, xmp=XMP, comment=b"GEHEIM-Kommentar")
    return buf.getvalue()


@pytest.fixture
def sample(tmp_path):
    """Ein PDF mit Metadaten an allen unterstützten Stellen, jeweils mit „GEHEIM“."""
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(200, 200))
    pdf.trailer.Info = pdf.make_indirect(Dictionary(
        Author="GEHEIM-Autor", Title="GEHEIM-Titel", Producer="GEHEIM-Producer",
        CreationDate="D:20240506070809+02'00'", Firma="GEHEIM-Firma", Trapped=Name.Unknown))
    pdf.Root.Metadata = pdf.make_stream(XMP, Type=Name.Metadata, Subtype=Name.XML)
    pdf.Root.Lang = String("de-DE")

    image = pdf.make_stream(
        make_jpeg(), Type=Name.XObject, Subtype=Name.Image, Width=48, Height=32,
        ColorSpace=Name.DeviceRGB, BitsPerComponent=8, Filter=Name.DCTDecode)
    page.obj.Resources = Dictionary(XObject=Dictionary(Im0=image))
    page.obj.Contents = pdf.make_stream(b"q 100 0 0 80 20 20 cm /Im0 Do Q")
    page.obj.LastModified = String("D:20240101000000Z")
    page.obj.PieceInfo = Dictionary(GEHEIMApp=Dictionary(
        LastModified=String("D:20230101000000Z"), Private=String("GEHEIM-Privat")))
    page.obj.Annots = Array([
        Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[0, 0, 10, 10],
                   Contents="Bitte prüfen", T="GEHEIM-Verfasser", M="D:20240202"),
        pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=[0, 0, 5, 5],
                                     FT=Name.Tx, T="Feldname")),
    ])
    pdf.Root.AcroForm = Dictionary(Fields=Array([page.obj.Annots[1]]))
    data = pdf.make_stream(b"inhalt", Type=Name.EmbeddedFile, Params=Dictionary(
        CreationDate="D:20220101", Size=6))
    spec = pdf.make_indirect(Dictionary(
        Type=Name.Filespec, F="liste.txt", UF="liste.txt", Desc="GEHEIM-Beschreibung",
        EF=Dictionary(F=data)))
    pdf.Root.Names = Dictionary(EmbeddedFiles=Dictionary(Names=Array([String("liste.txt"), spec])))
    path = tmp_path / "beispiel.pdf"
    pdf.save(path)
    return path


def all_bytes(path, password="") -> bytes:
    """Rohdaten der Datei plus alle dekodierten Objekte und Streams."""
    out = [path.read_bytes()]
    with pikepdf.open(path, password=password) as pdf:
        for obj in pdf.objects:
            as_dict = pikepdf.Dictionary(dict(obj.items())) if isinstance(obj, pikepdf.Stream) else obj
            out.append(as_dict.unparse())
            if isinstance(obj, pikepdf.Stream):
                out.append(obj.read_raw_bytes())
                try:
                    out.append(obj.read_bytes())
                except pikepdf.PdfError:
                    pass
    return b"\n".join(out)
