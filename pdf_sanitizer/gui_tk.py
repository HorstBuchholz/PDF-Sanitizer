"""Schlanke Oberfläche mit Tk, zum Vergleich mit der Qt-Fassung in gui.py."""

import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import pikepdf

from . import __version__, selftest
from .document import Entry, PdfDocument
from .replacements import Item, ReplacementList

APP_NAME = "PDF-Sanitizer"
_MAC = sys.platform == "darwin"
_MOD = "Command" if _MAC else "Control"
_MOD_LABEL = "Cmd" if _MAC else "Strg"
_PDF_TYPES = [("PDF-Dateien", "*.pdf")]


def data_folder() -> Path:
    """Derselbe Ordner wie in der Qt-Fassung, damit beide eine Ersetzungsliste teilen."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    elif _MAC:
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / APP_NAME


class _Dialog(tk.Toplevel):
    """Modales Fenster; `result` bleibt None, wenn abgebrochen wird."""

    def __init__(self, parent, title: str):
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.transient(parent)
        self.result = None
        self.body = ttk.Frame(self, padding=12)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _: self.destroy())

    def add_buttons(self, accept: str) -> None:
        row = ttk.Frame(self.body)
        row.pack(fill="x", side="bottom", pady=(12, 0))
        ttk.Button(row, text="Abbrechen", command=self.destroy).pack(side="right")
        ttk.Button(row, text=accept, command=self.accept).pack(side="right", padx=6)

    def accept(self) -> None:
        raise NotImplementedError

    def show(self):
        self.update_idletasks()
        parent = self.master
        self.geometry(f"+{parent.winfo_rootx() + 80}+{parent.winfo_rooty() + 80}")
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        self.wait_window()
        return self.result


class ReplaceDialog(_Dialog):
    def __init__(self, parent, entries: list[Entry], replacements: ReplacementList):
        super().__init__(parent, "Ersetzen")
        text = (f"Neuer Wert für „{entries[0].name}“:" if len(entries) == 1
                else f"Neuer Wert für {len(entries)} ausgewählte Einträge:")
        self._all = replacements.suggestions(e.name for e in entries)
        self.value = tk.StringVar(self, entries[0].value)
        ttk.Label(self.body, text=text).pack(anchor="w")
        self.combo = ttk.Combobox(self.body, textvariable=self.value, values=self._all, width=70)
        self.combo.pack(fill="x", pady=6)
        self.combo.configure(postcommand=self._filter)
        if any(e.kind == "date" for e in entries):
            hint = "Datum zum Beispiel als 2026-01-31 oder 2026-01-31T14:30:00"
        elif any(e.kind == "mark" for e in entries):
            hint = ("Bearbeitungsmarke in PDF-Schreibweise, "
                    "zum Beispiel /Name oder /Name <</v 0>>")
        else:
            hint = "Der Pfeil rechts öffnet die Liste bisher gefundener Werte."
        ttk.Label(self.body, text=hint).pack(anchor="w")
        self._start = entries[0].value
        self.add_buttons("Ersetzen")
        self.bind("<Return>", lambda _: self.accept())
        self.combo.focus_set()
        self.combo.selection_range(0, "end")

    def _filter(self) -> None:
        """Zeigt nach dem Tippen nur passende Vorschläge."""
        text = self.value.get().casefold()
        hits = [v for v in self._all if text in v.casefold()]
        unchanged = self.value.get() == self._start
        self.combo.configure(values=self._all if unchanged or not hits else hits)

    def accept(self) -> None:
        self.result = self.value.get()
        self.destroy()


class ItemDialog(_Dialog):
    def __init__(self, parent, item: Item):
        super().__init__(parent, "Listeneintrag")
        self.fields = []
        for label, value in zip(("Eintrag", "Wert"), item):
            ttk.Label(self.body, text=label).pack(anchor="w")
            field = ttk.Entry(self.body, width=60)
            field.insert(0, value)
            field.pack(fill="x", pady=(0, 6))
            self.fields.append(field)
        self.add_buttons("Übernehmen")
        self.bind("<Return>", lambda _: self.accept())
        self.fields[1].focus_set()

    def accept(self) -> None:
        self.result = Item(*(f.get() for f in self.fields))
        self.destroy()


class ReplacementListDialog(_Dialog):
    def __init__(self, parent, replacements: ReplacementList):
        super().__init__(parent, "Ersetzungsliste")
        self._replacements = replacements
        self.items = list(replacements.items)
        self.filter = tk.StringVar(self)
        self.collect = tk.BooleanVar(self, replacements.collect)

        ttk.Label(self.body, text="Zum Ändern doppelt klicken. "
                                  "Die Liste liegt nur auf diesem Rechner.").pack(anchor="w")
        ttk.Entry(self.body, textvariable=self.filter).pack(fill="x", pady=6)
        self.filter.trace_add("write", lambda *_: self.refresh())
        self.add_buttons("Speichern")
        ttk.Checkbutton(self.body, variable=self.collect,
                        text="Werte aus geöffneten PDFs automatisch aufnehmen"
                        ).pack(anchor="w", side="bottom", pady=(8, 0))
        row = ttk.Frame(self.body)
        row.pack(fill="x", side="bottom", pady=(6, 0))
        ttk.Button(row, text="Hinzufügen", command=self.add).pack(side="left")
        ttk.Button(row, text="Auswahl entfernen", command=self.remove).pack(side="left", padx=6)
        self.table = _table(self.body, {"name": ("Eintrag", 200), "value": ("Wert", 380)}, 14)
        self.table.bind("<Double-1>", lambda e: self.edit(self.table.identify_row(e.y)))
        self.refresh()

    def refresh(self) -> None:
        self.table.delete(*self.table.get_children())
        text = self.filter.get().casefold()
        for i, item in enumerate(self.items):
            if any(text in part.casefold() for part in item):
                self.table.insert("", "end", iid=str(i), values=item)

    def add(self) -> None:
        if item := ItemDialog(self, Item("", "")).show():
            self.items.append(item)
            self.filter.set("")

    def edit(self, row: str) -> None:
        if row and (item := ItemDialog(self, self.items[int(row)]).show()):
            self.items[int(row)] = item
            self.refresh()

    def remove(self) -> None:
        chosen = {int(i) for i in self.table.selection()}
        self.items = [item for i, item in enumerate(self.items) if i not in chosen]
        self.refresh()

    def accept(self) -> None:
        store = self._replacements
        previous = store.items, store.collect
        store.collect = self.collect.get()
        store.set_items(self.items)
        try:
            store.save()
        except OSError as exc:
            store.items, store.collect = previous
            messagebox.showerror(
                APP_NAME, f"Die Liste konnte nicht gespeichert werden.\n\n{exc}", parent=self)
            return
        self.destroy()


def _table(parent, columns: dict[str, tuple[str, int]], height: int) -> ttk.Treeview:
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    table = ttk.Treeview(frame, columns=list(columns), show="headings", height=height,
                         selectmode="extended")
    for key, (label, width) in columns.items():
        table.heading(key, text=label, anchor="w")
        table.column(key, width=width, stretch=key == "value")
    bar = ttk.Scrollbar(frame, command=table.yview)
    table.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    table.pack(side="left", fill="both", expand=True)
    return table


class MainWindow(tk.Tk):
    def __init__(self, replacements: ReplacementList):
        super().__init__()
        self.replacements = replacements
        self.doc: PdfDocument | None = None
        self.dirty = False
        self._sort: tuple[str, bool] | None = None
        self._rows: dict[str, Entry] = {}
        self.filter = tk.StringVar(self)
        self.geometry("1000x640")
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        if not _MAC:
            ttk.Style(self).configure("Treeview", rowheight=int(self.winfo_fpixels("0.24i")))

        self._build_actions()
        self.hint = tk.Label(self, bg="#fff3cd", fg="#533f03", anchor="w", padx=8, pady=6,
                             text="Dieses PDF ist digital signiert. "
                                  "Beim Speichern wird die Signatur ungültig.")
        search = ttk.Frame(self, padding=(8, 4))
        search.pack(fill="x")
        self._search_row = search
        ttk.Label(search, text="Filter:").pack(side="left")
        ttk.Entry(search, textvariable=self.filter).pack(side="left", fill="x", expand=True, padx=6)
        self.filter.trace_add("write", lambda *_: self._show_rows())

        footer = ttk.Frame(self, padding=(8, 4))
        footer.pack(fill="x", side="bottom")
        self.status = ttk.Label(footer)
        self.status.pack(side="left")
        ttk.Label(footer, text=f"Version {__version__} (schlank)").pack(side="right")

        columns = {"source": ("Bereich", 120), "location": ("Ort", 120), "name": ("Eintrag", 300),
                   "value": ("Wert", 440)}
        self.table = _table(self, columns, 20)
        for key in columns:
            self.table.heading(key, command=lambda key=key: self._sort_by(key))
        self.table.bind("<<TreeviewSelect>>", lambda _: self._update_actions())
        self.table.bind("<Double-1>", self._double_click)
        self.table.bind("<Delete>", lambda _: self.delete_selected())
        self.table.bind(f"<{_MOD}-a>", self._select_all)
        self.table.bind("<Button-2>" if _MAC else "<Button-3>", self._context_menu)
        self._refresh()

    def _build_actions(self) -> None:
        self._menus: dict[str, list[tuple[tk.Menu, int]]] = {}
        self._buttons: dict[str, ttk.Button] = {}
        commands = {
            "open": ("PDF öffnen", self.choose_file, "o"),
            "close": ("PDF schließen", self.close_file, "w"),
            "save": ("Speichern unter", self.save, "s"),
            "reset": ("Änderungen verwerfen", self.reset, None),
            "replace": ("Ersetzen", self.replace_selected, "r"),
            "delete": ("Löschen", self.delete_selected, None),
            "delete_all": ("Alles löschen", self.delete_all, None),
            "same": ("Alle mit gleichem Wert auswählen", self.select_same_value, None),
            "traces": ("Bearbeitungsspuren auswählen", self.select_traces, None),
            "list": ("Ersetzungsliste", self.edit_replacements, "l"),
        }

        def fill(menu: tk.Menu, *keys: str) -> tk.Menu:
            for key in keys:
                if key == "-":
                    menu.add_separator()
                    continue
                label, command, shortcut = commands[key]
                menu.add_command(label=label, command=command, accelerator=(
                    f"{_MOD_LABEL}+{shortcut.upper()}" if shortcut else ""))
                self._menus.setdefault(key, []).append((menu, menu.index("end")))
            return menu

        bar = tk.Menu(self, tearoff=False)
        file_menu = fill(tk.Menu(bar, tearoff=False), "open", "close", "save", "reset")
        if _MAC:
            self.createcommand("tkAboutDialog", self.show_about)
            self.createcommand("::tk::mac::Quit", self.quit_app)
            self.createcommand("::tk::mac::OpenDocument", lambda *paths: self.open_file(paths[0]))
        else:
            file_menu.add_separator()
            file_menu.add_command(label="Beenden", command=self.quit_app)
        bar.add_cascade(label="Datei", menu=file_menu)
        bar.add_cascade(label="Bearbeiten", menu=fill(
            tk.Menu(bar, tearoff=False), "replace", "delete", "delete_all", "same", "traces", "-",
            "list"))
        help_menu = tk.Menu(bar, tearoff=False)
        help_menu.add_command(label=f"Über {APP_NAME}", command=self.show_about)
        bar.add_cascade(label="Hilfe", menu=help_menu)
        self.configure(menu=bar)
        self.context = fill(tk.Menu(self, tearoff=False), "replace", "delete", "same")

        tools = ttk.Frame(self, padding=(8, 8, 8, 0))
        tools.pack(fill="x")
        for key in ("open", "close", "save", "replace", "delete", "delete_all", "traces", "list"):
            button = ttk.Button(tools, text=commands[key][0], command=commands[key][1])
            button.pack(side="left", padx=(0, 4))
            self._buttons[key] = button
        for _, command, shortcut in commands.values():
            if shortcut:
                self.bind(f"<{_MOD}-{shortcut}>", lambda _, command=command: command())

    # --- Anzeige ----------------------------------------------------------

    def _refresh(self) -> None:
        position = self.table.yview()[0]
        name = self.doc.path.name if self.doc else ""
        self.title(f"{name}{' *' if self.dirty else ''} – {APP_NAME}" if name else APP_NAME)
        if self.doc and self.doc.is_signed:
            self.hint.pack(fill="x", before=self._search_row, padx=8, pady=(8, 0))
        else:
            self.hint.pack_forget()
        self._show_rows()
        self.table.yview_moveto(position)

    def _show_rows(self) -> None:
        text = self.filter.get().casefold()
        rows = []
        for number, entry in enumerate(self.doc.entries() if self.doc else []):
            values = (entry.source, entry.location, entry.name, " ".join(entry.value.split()))
            if any(text in v.casefold() for v in values):
                rows.append((str(number), entry, values))
        if self._sort:
            column = self.table["columns"].index(self._sort[0])
            rows.sort(key=lambda r: r[2][column].casefold(), reverse=self._sort[1])
        self.table.delete(*self.table.get_children())
        self._rows = {}
        for row, entry, values in rows:
            self._rows[row] = entry
            self.table.insert("", "end", iid=row, values=values)
        self._update_actions()

    def _sort_by(self, column: str) -> None:
        # Klickfolge: aufsteigend, absteigend, Reihenfolge des Dokuments
        self._sort = {None: (column, False), (column, False): (column, True),
                      (column, True): None}.get(self._sort, (column, False))
        self._show_rows()

    def selected_entries(self) -> list[Entry]:
        return [self._rows[i] for i in self.table.selection() if i in self._rows]

    def _update_actions(self) -> None:
        selected = self.selected_entries()
        entries = self.doc.entries() if self.doc else []
        enabled = {
            "close": self.doc is not None,
            "save": self.doc is not None,
            "reset": self.dirty,
            "replace": bool(selected) and all(e.can_replace for e in selected),
            "delete": bool(selected) and all(e.can_delete for e in selected),
            "delete_all": any(e.can_delete for e in entries),
            "same": len(selected) == 1,
            "traces": any(e.is_trace and e.can_delete for e in entries),
        }
        for key, on in enabled.items():
            state = "normal" if on else "disabled"
            for menu, index in self._menus.get(key, []):
                menu.entryconfigure(index, state=state)
            if key in self._buttons:
                self._buttons[key].configure(state=state)
        if self.doc is None:
            text = "PDF öffnen, um die Metadaten zu sehen."
        else:
            text = f"{len(entries)} Einträge"
            if len(self._rows) != len(entries):
                text += f", {len(self._rows)} angezeigt"
            if selected:
                text += f", {len(selected)} ausgewählt"
        self.status.configure(text=text)

    def _double_click(self, event) -> None:
        if self.table.identify_row(event.y):
            self.replace_selected()

    def _select_all(self, _event) -> str:
        self.table.selection_set(self.table.get_children())
        return "break"

    def _context_menu(self, event) -> None:
        row = self.table.identify_row(event.y)
        if row:
            if row not in self.table.selection():
                self.table.selection_set(row)
            self._update_actions()
            self.context.tk_popup(event.x_root, event.y_root)

    def _error(self, text: str, exc: Exception) -> None:
        messagebox.showerror(APP_NAME, f"{text}\n\n{exc}", parent=self)

    def show_about(self) -> None:
        messagebox.showinfo(f"Über {APP_NAME}",
                            f"{APP_NAME}\nVersion {__version__} (schlank)\n\n"
                            "Zeigt, löscht und ersetzt Metadaten in PDF-Dateien.", parent=self)

    # --- Datei ------------------------------------------------------------

    def _may_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel(
            APP_NAME, "Die Änderungen sind noch nicht gespeichert. Jetzt speichern?", parent=self)
        if answer is None:
            return False
        return self.save() if answer else True

    def choose_file(self) -> None:
        folder = str(self.doc.path.parent) if self.doc else None
        name = filedialog.askopenfilename(parent=self, title="PDF öffnen", initialdir=folder,
                                          filetypes=_PDF_TYPES)
        if name:
            self.open_file(name)

    def open_file(self, path: str | Path) -> bool:
        return self._may_discard() and self._load(Path(path))

    def _load(self, path: Path) -> bool:
        password = ""
        while True:
            try:
                doc = PdfDocument(path, password)
                entries = doc.entries()
                break
            except pikepdf.PasswordError:
                text = "Passwort ist falsch. Bitte erneut eingeben:" if password else "Passwort:"
                password = simpledialog.askstring(path.name, text, show="•", parent=self)
                if password is None:
                    return False
            except Exception as exc:  # beschädigte PDFs dürfen die App nicht beenden
                self._error(f"„{path.name}“ konnte nicht geöffnet werden.", exc)
                return False
        if self.doc:
            self.doc.close()
        self.doc, self.dirty, self._sort = doc, False, None
        self.filter.set("")
        self._refresh()
        if self.replacements.add_found(entries):
            try:
                self.replacements.save()
            except OSError as exc:
                self._error("Die Ersetzungsliste konnte nicht gespeichert werden.", exc)
        return True

    def close_file(self) -> None:
        if self.doc and self._may_discard():
            self.doc.close()
            self.doc, self.dirty = None, False
            self.filter.set("")
            self._refresh()

    def reset(self) -> None:
        if self.dirty and messagebox.askokcancel(
                APP_NAME, "Alle Änderungen seit dem Öffnen verwerfen?", parent=self):
            self._load(self.doc.path)

    def save(self) -> bool:
        if self.doc is None:
            return False
        target = self.doc.suggested_target
        name = filedialog.asksaveasfilename(
            parent=self, title="Bereinigte Kopie speichern", initialdir=str(target.parent),
            initialfile=target.name, defaultextension=".pdf", filetypes=_PDF_TYPES)
        if not name:
            return False
        try:
            self.doc.save(name)
        except Exception as exc:
            self._error("Die Datei konnte nicht gespeichert werden.", exc)
            return False
        self.dirty = False
        self._refresh()
        self.status.configure(text=f"Gespeichert: {name}")
        return True

    def quit_app(self) -> None:
        if self._may_discard():
            if self.doc:
                self.doc.close()
                self.doc = None
            self.destroy()

    # --- Bearbeiten -------------------------------------------------------

    def _change(self, action) -> bool:
        before = [(e.id, e.value) for e in self.doc.entries()]
        ok = True
        try:
            action()
        except Exception as exc:
            self._error("Die Änderung war nicht möglich.", exc)
            ok = False
        if [(e.id, e.value) for e in self.doc.entries()] != before:
            self.dirty = True
        self._refresh()
        return ok

    def delete_selected(self) -> None:
        selected = self.selected_entries()
        if selected and all(e.can_delete for e in selected):
            self._change(lambda: self.doc.delete(*(e.id for e in selected)))

    def delete_all(self) -> None:
        if self.doc and messagebox.askokcancel(
                APP_NAME, "Alle löschbaren Einträge entfernen? Das Original bleibt unverändert.",
                parent=self):
            self._change(self.doc.delete_all)

    def replace_selected(self) -> None:
        selected = self.selected_entries()
        if not selected or not all(e.can_replace for e in selected):
            return
        while (value := ReplaceDialog(self, selected, self.replacements).show()) is not None:
            if self._change(lambda: self.doc.replace_many([e.id for e in selected], value)):
                break

    def _select(self, wanted) -> None:
        self.filter.set("")
        rows = [row for row, entry in self._rows.items() if wanted(entry)]
        self.table.selection_set(rows)
        if rows:
            self.table.see(rows[0])
        self._update_actions()

    def select_same_value(self) -> None:
        selected = self.selected_entries()
        if len(selected) == 1:
            self._select(lambda e: e.value == selected[0].value)

    def select_traces(self) -> None:
        self._select(lambda e: e.is_trace and e.can_delete)

    def edit_replacements(self) -> None:
        ReplacementListDialog(self, self.replacements).show()


def main() -> int:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sonst unscharf auf feinen Bildschirmen
    window = MainWindow(ReplacementList(data_folder() / "ersetzungsliste.json"))
    if sys.argv[1:] == ["--selbsttest"]:
        window.update()
        return selftest.run(window)
    if len(sys.argv) > 1:
        window.after(50, lambda: window.open_file(sys.argv[1]))
    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
