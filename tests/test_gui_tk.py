import pikepdf
import pytest

tk = pytest.importorskip("tkinter")

from pdf_sanitizer import PdfDocument, gui_tk  # noqa: E402
from pdf_sanitizer.replacements import Item, ReplacementList  # noqa: E402


@pytest.fixture
def window(sample, tmp_path):
    try:
        win = gui_tk.MainWindow(ReplacementList(tmp_path / "liste.json"))
    except tk.TclError as exc:
        pytest.skip(f"keine Anzeige: {exc}")
    assert win.open_file(sample)
    win.update()
    yield win
    if win.doc:
        win.doc.close()
    win.destroy()


def select(win, *names):
    win.table.selection_set([r for r, e in win._rows.items() if e.name in names])
    win.update()


def enabled(win, key):
    return str(win._buttons[key]["state"]) == "normal"


def answer(monkeypatch, *values):
    pending = list(values)
    monkeypatch.setattr(gui_tk.ReplaceDialog, "show",
                        lambda self: (self.destroy(), pending.pop(0) if pending else None)[1])


def test_edit_and_save(window, tmp_path, monkeypatch):
    assert len(window._rows) == len(window.doc.entries()) > 20
    select(window, "Titel")
    window.delete_selected()
    select(window, "Autor", "dc:creator[1]")
    answer(monkeypatch, "Neu")
    window.replace_selected()
    assert window.dirty and "*" in window.title()
    target = tmp_path / "ziel.pdf"
    monkeypatch.setattr(gui_tk.filedialog, "asksaveasfilename", lambda **k: str(target))
    assert window.save() and not window.dirty
    with PdfDocument(target) as doc:
        entries = {e.id: e.value for e in doc.entries()}
    assert "Info:/Title" not in entries
    assert entries["Info:/Author"] == entries["Root:XMP/dc:creator[1]"] == "Neu"


def test_sorting_and_filtering_keep_the_right_row(window):
    window._sort_by("value")
    window.filter.set("geheim-prod")
    window.update()
    assert len(window._rows) == 1
    select(window, "PDF erzeugt mit")
    window.delete_selected()
    assert "Info:/Producer" not in {e.id for e in window.doc.entries()}


def test_selection_helpers_and_buttons(window):
    window.select_traces()
    assert window.selected_entries() and all(e.is_trace for e in window.selected_entries())
    assert enabled(window, "delete")
    select(window, "Dateiname")
    assert enabled(window, "replace") and not enabled(window, "delete")
    select(window, "Titel")
    window.select_same_value()
    assert {e.source for e in window.selected_entries()} >= {"Dokumentinfo", "XMP"}


def test_invalid_date_asks_again(window, monkeypatch):
    errors = []
    monkeypatch.setattr(gui_tk.messagebox, "showerror", lambda *a, **k: errors.append(a))
    select(window, "Autor", "Erstellt am")
    answer(monkeypatch, "gestern", "2020-01-02")
    window.replace_selected()
    assert len(errors) == 1
    assert {e.id: e.value for e in window.doc.entries()}["Info:/Author"] == "2020-01-02"


def test_close_file_respects_unsaved_changes(window, monkeypatch):
    select(window, "Autor")
    window.delete_selected()
    monkeypatch.setattr(gui_tk.messagebox, "askyesnocancel", lambda *a, **k: None)
    window.close_file()
    assert window.doc is not None
    monkeypatch.setattr(gui_tk.messagebox, "askyesnocancel", lambda *a, **k: False)
    window.close_file()
    assert window.doc is None and not window._rows
    assert not enabled(window, "save") and not enabled(window, "traces")


def test_password(window, sample, monkeypatch):
    locked = sample.with_name("geschuetzt.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(owner="a", user="b"))
    answers = iter(["falsch", "b"])
    monkeypatch.setattr(gui_tk.simpledialog, "askstring", lambda *a, **k: next(answers))
    assert window.open_file(locked) and window.doc.path == locked


def test_dialogs(window, monkeypatch):
    select(window, "Autor")
    dialog = gui_tk.ReplaceDialog(window, window.selected_entries(), window.replacements)
    dialog.value.set("geheim-kam")
    dialog._filter()
    assert dialog.combo["values"] == ("GEHEIM-Kamera",)
    dialog.accept()
    assert dialog.result == "geheim-kam"

    editor = gui_tk.ReplacementListDialog(window, window.replacements)
    monkeypatch.setattr(gui_tk.ItemDialog, "show",
                        lambda self: (self.destroy(), Item("Feld", "Von Hand"))[1])
    editor.table.selection_set("0")
    removed = editor.items[0]
    editor.remove()
    editor.add()
    editor.collect.set(False)
    editor.accept()
    stored = ReplacementList(window.replacements.path)
    assert stored.items[-1] == ("Feld", "Von Hand") and removed not in stored.items
    assert stored.collect is False
