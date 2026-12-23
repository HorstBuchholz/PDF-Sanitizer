from pdf_sanitizer import PdfDocument
from pdf_sanitizer.replacements import Item, ReplacementList


def test_collects_values_but_no_dates_or_ids(sample, tmp_path):
    items = ReplacementList(tmp_path / "ordner" / "liste.json")
    with PdfDocument(sample) as doc:
        assert items.add_found(doc.entries()) > 5
        assert items.add_found(doc.entries()) == 0
    values = {i.value for i in items.items}
    assert {"GEHEIM-Autor", "GEHEIM-Kamera", "liste.txt"} <= values
    assert not any(v.startswith("20") for v in values)
    items.save()
    assert ReplacementList(items.path).items == items.items


def test_can_be_switched_off(sample, tmp_path):
    items = ReplacementList(tmp_path / "liste.json")
    items.collect = False
    items.save()
    items = ReplacementList(items.path)
    with PdfDocument(sample) as doc:
        assert items.add_found(doc.entries()) == 0


def test_suggestions_start_with_the_same_field(tmp_path):
    items = ReplacementList(tmp_path / "liste.json")
    items.set_items([Item("Titel", "A"), Item("Autor", "Z"), Item("Autor", "M"),
                     Item("Titel", "M"), Item("Titel", " "), Item("Titel", "A")])
    assert items.suggestions(["Autor"]) == ["M", "Z", "A"]


def test_damaged_list_is_kept_aside(tmp_path):
    path = tmp_path / "liste.json"
    path.write_text("kaputt")
    assert ReplacementList(path).items == []
    assert (tmp_path / "liste.defekt.json").read_text() == "kaputt"
