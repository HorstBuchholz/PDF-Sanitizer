"""Gemeinsamer Baustein: ein einzelner Metadaten-Eintrag in einem Container."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Field:
    key: str
    name: str
    value: str
    delete: Callable[[], None] | None = None
    replace: Callable[[str], None] | None = None


def describe_bytes(data: bytes) -> str:
    return f"({len(data)} Bytes Binärdaten)"
