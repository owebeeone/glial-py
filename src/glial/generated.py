"""GENERATED native Python types — do not edit."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

@dataclass(slots=True)
class Entry:
    key: str
    codec: str
    payload: bytes

@dataclass(slots=True)
class Snapshot:
    version: int
    entries: list[Entry]

