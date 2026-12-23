"""Fenster-Oberfläche."""

import sys
from contextlib import contextmanager
from pathlib import Path

import pikepdf
from PySide6.QtCore import QEvent, QSortFilterProxyModel, QStandardPaths, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QTableView, QTableWidget, QTableWidgetItem, QToolBar, QVBoxLayout, QWidget,
)

from . import __version__, selftest
from .document import Entry, PdfDocument
from .replacements import Item, ReplacementList

APP_NAME = "PDF-Sanitizer"
_ID = Qt.ItemDataRole.UserRole


@contextmanager
def _busy():
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def _buttons(dialog: QDialog, accept_text: str) -> QDialogButtonBox:
    box = QDialogButtonBox()
    box.addButton(accept_text, QDialogButtonBox.ButtonRole.AcceptRole)
    box.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class ReplaceDialog(QDialog):
    """Fragt den neuen Wert ab: aus der Liste gewählt oder frei eingegeben."""

    def __init__(self, entries: list[Entry], replacements: ReplacementList, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ersetzen")
        self.setMinimumWidth(520)
        if len(entries) == 1:
            text = f"Neuer Wert für „{entries[0].name}“:"
        else:
            text = f"Neuer Wert für {len(entries)} ausgewählte Einträge:"
        self.combo = QComboBox(editable=True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.addItems(replacements.suggestions(e.name for e in entries))
        self.combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.combo.completer().setCompletionMode(
            self.combo.completer().CompletionMode.PopupCompletion)
        self.combo.setCurrentText(entries[0].value)
        self.combo.lineEdit().selectAll()

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(text, textFormat=Qt.TextFormat.PlainText))
        layout.addWidget(self.combo)
        if any(e.kind == "date" for e in entries):
            layout.addWidget(QLabel("Datum zum Beispiel als 2026-01-31 oder 2026-01-31T14:30:00"))
        elif any(e.kind == "mark" for e in entries):
            layout.addWidget(QLabel("Bearbeitungsmarke in PDF-Schreibweise, "
                                    "zum Beispiel /Name oder /Name <</v 0>>"))
        else:
            layout.addWidget(QLabel("Der Pfeil rechts öffnet die Liste bisher gefundener Werte."))
        layout.addWidget(_buttons(self, "Ersetzen"))

    def value(self) -> str:
        return self.combo.currentText()


class ReplacementListDialog(QDialog):
    """Bearbeitet die Liste bisher gefundener Werte."""

    def __init__(self, replacements: ReplacementList, parent=None):
        super().__init__(parent)
        self._replacements = replacements
        self.setWindowTitle("Ersetzungsliste")
        self.resize(640, 480)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Eintrag", "Wert"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 220)
        for item in replacements.items:
            self._append(*item)

        self.filter = QLineEdit(placeholderText="Filtern", clearButtonEnabled=True)
        self.filter.textChanged.connect(self._apply_filter)
        add = QPushButton("Hinzufügen")
        add.clicked.connect(self.add_row)
        remove = QPushButton("Auswahl entfernen")
        remove.clicked.connect(self.remove_selected)
        self.collect = QCheckBox("Werte aus geöffneten PDFs automatisch aufnehmen")
        self.collect.setChecked(replacements.collect)

        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Zum Ändern doppelt auf ein Feld klicken. "
                                "Die Liste liegt nur auf diesem Rechner."))
        layout.addWidget(self.filter)
        layout.addWidget(self.table)
        layout.addLayout(row)
        layout.addWidget(self.collect)
        layout.addWidget(_buttons(self, "Speichern"))

    def _append(self, name: str, value: str) -> int:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(value))
        return row

    def _apply_filter(self, text: str) -> None:
        text = text.casefold()
        for row in range(self.table.rowCount()):
            hit = any(text in self.table.item(row, c).text().casefold() for c in (0, 1))
            self.table.setRowHidden(row, not hit)

    def add_row(self) -> None:
        self.filter.clear()
        row = self._append("", "")
        self.table.setCurrentCell(row, 1)
        self.table.editItem(self.table.item(row, 1))

    def remove_selected(self) -> None:
        rows = {i.row() for i in self.table.selectedIndexes()}
        for row in sorted(rows, reverse=True):
            if not self.table.isRowHidden(row):
                self.table.removeRow(row)

    def accept(self) -> None:
        self.table.setCurrentItem(None)  # schließt ein noch offenes Eingabefeld ab
        previous = self._replacements.items, self._replacements.collect
        self._replacements.collect = self.collect.isChecked()
        self._replacements.set_items(
            Item(self.table.item(r, 0).text(), self.table.item(r, 1).text())
            for r in range(self.table.rowCount()))
        try:
            self._replacements.save()
        except OSError as exc:
            self._replacements.items, self._replacements.collect = previous
            QMessageBox.critical(self, APP_NAME, f"Die Liste konnte nicht gespeichert werden.\n\n{exc}")
            return
        super().accept()


class MainWindow(QMainWindow):
    def __init__(self, replacements: ReplacementList):
        super().__init__()
        self.replacements = replacements
        self.doc: PdfDocument | None = None
        self.dirty = False
        self.resize(1000, 640)
        self.setAcceptDrops(True)

        self.model = QStandardItemModel(0, 4)
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(lambda _: self.replace_selected())
        self.table.selectionModel().selectionChanged.connect(self._update_actions)

        self.filter = QLineEdit(placeholderText="Einträge filtern", clearButtonEnabled=True)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        self.filter.textChanged.connect(self._update_actions)
        self.hint = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.hint.setStyleSheet(
            "background: #fff3cd; color: #533f03; padding: 8px; border-radius: 4px;")

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.hint)
        layout.addWidget(self.filter)
        layout.addWidget(self.table)
        self.setCentralWidget(central)

        self._create_actions()
        self._refresh()

    def _create_actions(self) -> None:
        def action(text: str, slot, shortcut=None) -> QAction:
            a = QAction(text, self)
            a.triggered.connect(lambda _=False: slot())
            if shortcut is not None:
                a.setShortcut(QKeySequence(shortcut))
            return a

        std = QKeySequence.StandardKey
        self.open_action = action("PDF öffnen", self.choose_file, std.Open)
        self.close_action = action("PDF schließen", self.close_file, std.Close)
        self.save_action = action("Speichern unter", self.save, std.Save)
        self.replace_action = action("Ersetzen", self.replace_selected, "Ctrl+R")
        self.delete_action = action("Löschen", self.delete_selected, std.Delete)
        self.delete_all_action = action("Alles löschen", self.delete_all)
        self.same_action = action("Alle mit gleichem Wert auswählen", self.select_same_value)
        self.trace_action = action("Bearbeitungsspuren auswählen", self.select_traces)
        self.trace_action.setToolTip(
            "Wählt alles aus, was auf eine Bearbeitung oder das Programm Infix hinweist")
        self.reset_action = action("Änderungen verwerfen", self.reset)
        self.list_action = action("Ersetzungsliste", self.edit_replacements, "Ctrl+L")
        quit_action = action("Beenden", self.close, std.Quit)
        quit_action.setMenuRole(QAction.MenuRole.QuitRole)

        bar = QToolBar("Aktionen", movable=False)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        bar.addActions([self.open_action, self.close_action, self.save_action])
        bar.addSeparator()
        bar.addActions([self.replace_action, self.delete_action, self.delete_all_action])
        bar.addSeparator()
        bar.addActions([self.trace_action, self.list_action])
        self.addToolBar(bar)

        file_menu = self.menuBar().addMenu("Datei")
        file_menu.addActions([self.open_action, self.close_action, self.save_action,
                              self.reset_action])
        file_menu.addSeparator()
        file_menu.addAction(quit_action)
        edit_menu = self.menuBar().addMenu("Bearbeiten")
        edit_menu.addActions([self.replace_action, self.delete_action, self.delete_all_action,
                              self.same_action, self.trace_action])
        edit_menu.addSeparator()
        edit_menu.addAction(self.list_action)
        about = action(f"Über {APP_NAME}", self.show_about)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        self.menuBar().addMenu("Hilfe").addAction(about)
        self.statusBar().addPermanentWidget(QLabel(f"Version {__version__}"))

    # --- Anzeige ----------------------------------------------------------

    def _refresh(self) -> None:
        entries = self.doc.entries() if self.doc else []
        self.model.clear()
        self.model.setHorizontalHeaderLabels(["Bereich", "Ort", "Eintrag", "Wert"])
        for entry in entries:
            texts = [entry.source, entry.location, entry.name, " ".join(entry.value.split())]
            row = [QStandardItem(t) for t in texts]
            row[0].setData(entry.id, _ID)
            row[3].setToolTip(entry.value[:1000] if len(entry.value) > 60 else "")
            self.model.appendRow(row)
        for column, width in enumerate((120, 100, 300)):
            self.table.setColumnWidth(column, width)
        # Ohne gewählte Spalte bleibt die Reihenfolge aus dem Dokument.
        self.proxy.sort(-1)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)

        name = self.doc.path.name if self.doc else ""
        self.setWindowTitle(f"{name}[*] – {APP_NAME}" if name else APP_NAME)
        self.setWindowModified(self.dirty)
        self.hint.setVisible(bool(self.doc) and self.doc.is_signed)
        self.hint.setText("Dieses PDF ist digital signiert. "
                          "Beim Speichern wird die Signatur ungültig.")
        self._update_actions()

    def selected_entries(self) -> list[Entry]:
        if self.doc is None:
            return []
        ids = {self.model.item(self.proxy.mapToSource(i).row(), 0).data(_ID)
               for i in self.table.selectionModel().selectedRows()}
        return [e for e in self.doc.entries() if e.id in ids]

    def _update_actions(self, *_) -> None:
        selected = self.selected_entries()
        self.save_action.setEnabled(self.doc is not None)
        self.close_action.setEnabled(self.doc is not None)
        self.reset_action.setEnabled(self.dirty)
        self.replace_action.setEnabled(bool(selected) and all(e.can_replace for e in selected))
        self.delete_action.setEnabled(bool(selected) and all(e.can_delete for e in selected))
        self.same_action.setEnabled(len(selected) == 1)
        self.trace_action.setEnabled(bool(self._trace_ids()))
        self.delete_all_action.setEnabled(
            self.doc is not None and any(e.can_delete for e in self.doc.entries()))
        if self.doc:
            text = f"{self.model.rowCount()} Einträge"
            if self.proxy.rowCount() != self.model.rowCount():
                text += f", {self.proxy.rowCount()} angezeigt"
            if selected:
                text += f", {len(selected)} ausgewählt"
            self.statusBar().showMessage(text)
        else:
            self.statusBar().showMessage("PDF öffnen oder in dieses Fenster ziehen.")

    def _context_menu(self, pos) -> None:
        if self.selected_entries():
            menu = QMenu(self)
            menu.addActions([self.replace_action, self.delete_action, self.same_action])
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def _error(self, text: str, exc: Exception) -> None:
        QMessageBox.critical(self, APP_NAME, f"{text}\n\n{exc}")

    # --- Datei ------------------------------------------------------------

    def _may_discard(self) -> bool:
        if not self.dirty:
            return True
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME,
                          "Die Änderungen sind noch nicht gespeichert.", parent=self)
        save = box.addButton("Speichern unter", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Verwerfen", QMessageBox.ButtonRole.DestructiveRole)
        box.setEscapeButton(box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is save:
            return self.save()
        return box.clickedButton() is discard

    def choose_file(self) -> None:
        folder = str(self.doc.path.parent) if self.doc else ""
        name, _ = QFileDialog.getOpenFileName(self, "PDF öffnen", folder, "PDF-Dateien (*.pdf)")
        if name:
            self.open_file(name)

    def open_file(self, path: str | Path) -> bool:
        if not self._may_discard():
            return False
        return self._load(Path(path))

    def _load(self, path: Path) -> bool:
        password = ""
        while True:
            try:
                with _busy():
                    doc = PdfDocument(path, password)
                    entries = doc.entries()
                break
            except pikepdf.PasswordError:
                text = "Passwort ist falsch. Bitte erneut eingeben:" if password else "Passwort:"
                password, ok = QInputDialog.getText(
                    self, path.name, text, QLineEdit.EchoMode.Password)
                if not ok:
                    return False
            except Exception as exc:  # beschädigte PDFs dürfen die App nicht beenden
                self._error(f"„{path.name}“ konnte nicht geöffnet werden.", exc)
                return False
        if self.doc:
            self.doc.close()
        self.doc, self.dirty = doc, False
        self.filter.clear()
        self._refresh()
        self._remember(entries)
        return True

    def _remember(self, entries: list[Entry]) -> None:
        if self.replacements.add_found(entries):
            try:
                self.replacements.save()
            except OSError as exc:
                self._error("Die Ersetzungsliste konnte nicht gespeichert werden.", exc)

    def close_file(self) -> None:
        """Gibt das PDF frei, ohne die App zu beenden."""
        if self.doc and self._may_discard():
            self.doc.close()
            self.doc, self.dirty = None, False
            self.filter.clear()
            self._refresh()

    def show_about(self) -> None:
        QMessageBox.about(self, f"Über {APP_NAME}",
                          f"{APP_NAME}\nVersion {__version__}\n\n"
                          "Zeigt, löscht und ersetzt Metadaten in PDF-Dateien.")

    def reset(self) -> None:
        if self.doc and self._confirm("Alle Änderungen seit dem Öffnen verwerfen?", "Verwerfen"):
            self._load(self.doc.path)

    def save(self) -> bool:
        if self.doc is None:
            return False
        name, _ = QFileDialog.getSaveFileName(
            self, "Bereinigte Kopie speichern", str(self.doc.suggested_target),
            "PDF-Dateien (*.pdf)")
        if not name:
            return False
        try:
            with _busy():
                self.doc.save(name)
        except Exception as exc:
            self._error("Die Datei konnte nicht gespeichert werden.", exc)
            return False
        self.dirty = False
        self._refresh()
        self.statusBar().showMessage(f"Gespeichert: {name}")
        return True

    # --- Bearbeiten -------------------------------------------------------

    def _confirm(self, text: str, button: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, text, parent=self)
        yes = box.addButton(button, QMessageBox.ButtonRole.AcceptRole)
        box.setEscapeButton(box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return box.clickedButton() is yes

    def _change(self, action) -> bool:
        position = self.table.verticalScrollBar().value()
        before = [(e.id, e.value) for e in self.doc.entries()]
        ok = True
        try:
            with _busy():
                action()
        except Exception as exc:
            self._error("Die Änderung war nicht möglich.", exc)
            ok = False
        if [(e.id, e.value) for e in self.doc.entries()] != before:
            self.dirty = True
        self._refresh()
        self.table.verticalScrollBar().setValue(position)
        return ok

    def delete_selected(self) -> None:
        selected = self.selected_entries()
        if selected and all(e.can_delete for e in selected):
            self._change(lambda: self.doc.delete(*(e.id for e in selected)))

    def delete_all(self) -> None:
        if self.doc and self._confirm(
                "Alle löschbaren Einträge entfernen? Das Original bleibt unverändert.",
                "Alles löschen"):
            self._change(self.doc.delete_all)

    def replace_selected(self) -> None:
        selected = self.selected_entries()
        if not selected or not all(e.can_replace for e in selected):
            return
        dialog = ReplaceDialog(selected, self.replacements, self)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            value = dialog.value()
            if self._change(lambda: self.doc.replace_many([e.id for e in selected], value)):
                break

    def select_same_value(self) -> None:
        selected = self.selected_entries()
        if len(selected) != 1:
            return
        self._select({e.id for e in self.doc.entries() if e.value == selected[0].value})

    def _trace_ids(self) -> set[str]:
        entries = self.doc.entries() if self.doc else []
        return {e.id for e in entries if e.is_trace and e.can_delete}

    def select_traces(self) -> None:
        self.table.clearSelection()
        self._select(self._trace_ids())

    def _select(self, ids: set[str]) -> None:
        self.filter.clear()
        selection = self.table.selectionModel()
        flags = selection.SelectionFlag.Select | selection.SelectionFlag.Rows
        for row in range(self.model.rowCount()):
            item = self.model.item(row, 0)
            if item.data(_ID) in ids:
                selection.select(self.proxy.mapFromSource(item.index()), flags)

    def edit_replacements(self) -> None:
        ReplacementListDialog(self.replacements, self).exec()

    # --- Fensterereignisse ------------------------------------------------

    @staticmethod
    def _dropped_pdf(event) -> str | None:
        files = [u.toLocalFile() for u in event.mimeData().urls()]
        return files[0] if len(files) == 1 and files[0].lower().endswith(".pdf") else None

    def dragEnterEvent(self, event) -> None:
        if self._dropped_pdf(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if path := self._dropped_pdf(event):
            self.open_file(path)

    def closeEvent(self, event) -> None:
        if self._may_discard():
            if self.doc:
                self.doc.close()
                self.doc = None
            event.accept()
        else:
            event.ignore()


class Application(QApplication):
    """Nimmt auf dem Mac Dateien an, die per Doppelklick oder Dock geöffnet werden."""

    file_opened = Signal(str)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.FileOpen and event.file():
            self.file_opened.emit(event.file())
            return True
        return super().event(event)


def main() -> int:
    app = Application(sys.argv)
    app.setApplicationName(APP_NAME)
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    window = MainWindow(ReplacementList(Path(folder) / "ersetzungsliste.json"))
    app.file_opened.connect(window.open_file)
    window.show()
    if sys.argv[1:] == ["--selbsttest"]:
        return selftest.run(window)
    if len(sys.argv) > 1:
        window.open_file(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
