import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

import pikepdf  # noqa: E402

from pdf_sanitizer import PdfDocument, __version__, gui  # noqa: E402
from pdf_sanitizer.replacements import Item, ReplacementList  # noqa: E402


@pytest.fixture
def window(sample, tmp_path):
    app = QApplication.instance() or QApplication([])
    win = gui.MainWindow(ReplacementList(tmp_path / "liste.json"))
    win.show()
    assert win.open_file(sample)
    yield win
    win.dirty = False
    win.close()
    app.processEvents()


def select(win, *names):
    win.table.clearSelection()
    selection = win.table.selectionModel()
    for row in range(win.proxy.rowCount()):
        if win.proxy.index(row, 2).data() in names:
            selection.select(win.proxy.index(row, 0),
                             selection.SelectionFlag.Select | selection.SelectionFlag.Rows)


def answer_replace(monkeypatch, *values):
    pending = list(values)

    def exec_(dialog):
        if not pending:
            return QDialog.DialogCode.Rejected
        dialog.combo.setCurrentText(pending.pop(0))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(gui.ReplaceDialog, "exec", exec_)


def test_shows_entries_and_fills_the_list(window):
    assert window.model.rowCount() == len(window.doc.entries()) > 20
    assert "GEHEIM-Autor" in {i.value for i in window.replacements.items}
    assert window.replacements.path.exists()
    assert not window.isWindowModified()


def test_delete_replace_and_save(window, sample, tmp_path, monkeypatch):
    select(window, "Titel")
    window.delete_action.trigger()
    select(window, "Autor", "dc:creator[1]")
    answer_replace(monkeypatch, "Neu")
    window.replace_action.trigger()
    assert window.isWindowModified()
    target = tmp_path / "ziel.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
    assert window.save()
    assert not window.isWindowModified()
    with PdfDocument(target) as doc:
        entries = {e.id: e.value for e in doc.entries()}
    assert "Info:/Title" not in entries
    assert entries["Info:/Author"] == "Neu"


def test_same_value_selects_all_places(window):
    select(window, "Titel")
    window.same_action.trigger()
    places = {e.source for e in window.selected_entries()}
    assert places >= {"Dokumentinfo", "XMP"}


def test_sorting_and_filtering_keep_the_right_row(window):
    window.table.sortByColumn(3, gui.Qt.SortOrder.DescendingOrder)
    window.filter.setText("geheim-prod")
    assert window.proxy.rowCount() == 1
    window.table.selectRow(0)
    window.delete_action.trigger()
    assert "Info:/Producer" not in {e.id for e in window.doc.entries()}


def test_invalid_date_asks_again_and_changes_nothing(window, monkeypatch):
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: errors.append(a[2]))
    answer_replace(monkeypatch, "gestern", "2020-01-02")
    select(window, "Autor", "Erstellt am")
    window.replace_action.trigger()
    values = {e.id: e.value for e in window.doc.entries()}
    assert len(errors) == 1
    assert values["Info:/CreationDate"] == "2020-01-02T00:00:00"
    assert values["Info:/Author"] == "2020-01-02"


def test_actions_follow_the_selection(window):
    select(window, "Dateiname")
    assert window.replace_action.isEnabled() and not window.delete_action.isEnabled()
    window.table.clearSelection()
    assert not window.replace_action.isEnabled() and not window.delete_action.isEnabled()


def test_closing_with_changes_can_be_cancelled(window, monkeypatch):
    window.dirty = True
    monkeypatch.setattr(window, "_may_discard", lambda: False)
    assert not window.close()
    assert window.isVisible()
    monkeypatch.undo()


def test_password_and_broken_files(window, sample, monkeypatch):
    locked = sample.with_name("geschuetzt.pdf")
    with pikepdf.open(sample) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(owner="a", user="b"))
    answers = iter([("falsch", True), ("b", True)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: next(answers))
    assert window.open_file(locked)
    assert window.doc.path == locked

    broken = sample.with_name("defekt.pdf")
    broken.write_bytes(b"kein pdf")
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: errors.append(a[2]))
    assert not window.open_file(broken)
    assert len(errors) == 1 and window.doc.path == locked


def test_list_can_be_edited(window):
    dialog = gui.ReplacementListDialog(window.replacements, window)
    dialog.table.item(0, 1).setText("Geändert")
    dialog.table.selectRow(1)
    removed = Item(dialog.table.item(1, 0).text(), dialog.table.item(1, 1).text())
    count = dialog.table.rowCount()
    dialog.remove_selected()
    dialog.add_row()
    dialog.table.item(dialog.table.rowCount() - 1, 1).setText("Von Hand")
    dialog.collect.setChecked(False)
    dialog.accept()
    stored = ReplacementList(window.replacements.path)
    values = [i.value for i in stored.items]
    assert len(values) == count
    assert values[0] == "Geändert" and values[-1] == "Von Hand"
    assert removed not in stored.items
    assert stored.collect is False


def test_select_traces(window):
    window.trace_action.trigger()
    selected = window.selected_entries()
    assert selected and all(e.is_trace and e.can_delete for e in selected)
    assert window.delete_action.isEnabled()


def test_file_can_be_closed_without_quitting(window, sample, monkeypatch):
    select(window, "Autor")
    window.delete_action.trigger()
    monkeypatch.setattr(window, "_may_discard", lambda: False)
    window.close_action.trigger()
    assert window.doc is not None and window.isWindowModified()

    monkeypatch.setattr(window, "_may_discard", lambda: True)
    window.close_action.trigger()
    assert window.doc is None and window.model.rowCount() == 0
    assert window.isVisible() and not window.isWindowModified()
    for action in (window.close_action, window.save_action, window.delete_all_action,
                   window.trace_action, window.reset_action):
        assert not action.isEnabled()
    sample.rename(sample.with_name("umbenannt.pdf"))  # unter Windows nur ohne offene Datei möglich
    assert window.open_file(sample.with_name("umbenannt.pdf"))


def test_version_is_visible(window, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "about", lambda *a: shown.append(a[2]))
    window.show_about()
    assert f"Version {__version__}" in shown[0]
