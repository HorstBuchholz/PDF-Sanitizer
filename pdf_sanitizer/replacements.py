"""Bearbeitbare Liste bisher gefundener Werte, aus der Ersetzungen gewählt werden.

Die Liste enthält selbst persönliche Daten. Sie liegt nur auf diesem Rechner.
"""

import json
import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from .document import Entry

# Zeitpunkte und Zufallskennungen taugen nicht als Vorlage für andere Dokumente.
_DATE = re.compile(r"^\d{4}[-:]\d\d([-:]\d\d([T ]\d\d:\d\d.*)?)?$")
_IDENTIFIER = re.compile(r"^((uuid|xmp\.\w+|adobe:docid:\w+):.*|[0-9a-fA-F-]{32,36})$")


class Item(NamedTuple):
    name: str
    value: str


class ReplacementList:
    def __init__(self, path: Path):
        self.path = path
        self.collect = True  # gefundene Werte beim Öffnen automatisch aufnehmen
        self.items: list[Item] = []
        try:
            data = json.loads(path.read_text("utf-8"))
            self.collect = bool(data["collect"])
            self.items = [Item(str(i["name"]), str(i["value"])) for i in data["items"]]
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            # Unlesbare Liste beiseitelegen statt sie beim nächsten Speichern zu verlieren.
            os.replace(path, path.with_suffix(".defekt.json"))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"collect": self.collect, "items": [i._asdict() for i in self.items]},
            ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, self.path)

    def set_items(self, items: Iterable[Item]) -> None:
        """Übernimmt die bearbeitete Liste ohne leere und doppelte Zeilen."""
        clean = (Item(i.name.strip(), i.value.strip()) for i in items)
        self.items = list(dict.fromkeys(i for i in clean if i.value))

    def add_found(self, entries: Iterable[Entry]) -> int:
        """Nimmt neue Werte aus einem PDF auf und meldet deren Anzahl."""
        if not self.collect:
            return 0
        before = len(self.items)
        found = [Item(e.name, e.value) for e in entries
                 if e.can_replace and e.source != "Programmspur" and e.kind in ("text", "required")
                 and not _DATE.match(e.value) and not _IDENTIFIER.match(e.value)]
        self.set_items([*self.items, *found])
        return len(self.items) - before

    def suggestions(self, names: Iterable[str]) -> list[str]:
        """Alle Werte ohne Dopplungen; zuerst die, die zu denselben Feldern gehören."""
        wanted = set(names)
        ordered = sorted(self.items, key=lambda i: (i.name not in wanted, i.value.casefold()))
        return list(dict.fromkeys(i.value for i in ordered))
