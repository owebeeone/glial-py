"""One ordered, versioned snapshot per application directory."""

import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from filelock import FileLock
from taut.wire import codec, jsoncodec

from .generated import Entry, Snapshot
from .schema import SCHEMA


@dataclass(frozen=True)
class Codec:
    id: str
    encode: Callable[[object], bytes]
    decode: Callable[[bytes], object]


def json_bytes(value):
    return json.dumps(
        value, allow_nan=False, separators=(",", ":"), sort_keys=True
    ).encode()


JSON = Codec("json/v1", json_bytes, json.loads)


def sync_directory(path):
    if hasattr(os, "O_DIRECTORY"):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Store:
    def __init__(self, directory, encoding="cbor"):
        if encoding not in ("cbor", "json"):
            raise ValueError("expected cbor or json")
        root = Path(directory).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "glial.values"
        self._json = encoding == "json"
        self._lock = FileLock(str(self.path) + ".lock", timeout=5)
        with self._lock:
            self._load()

    def _dump(self, rows):
        data = asdict(Snapshot(1, [rows[k] for k in sorted(rows)]))
        if self._json:
            return jsoncodec.to_json(SCHEMA, "Snapshot", data).encode()
        return codec.encode(SCHEMA, "Snapshot", data)

    def _parse(self, raw):
        if self._json:
            data = jsoncodec.from_json(SCHEMA, "Snapshot", raw.decode())
        else:
            data = codec.decode(SCHEMA, "Snapshot", raw)
        if data["version"] != 1:
            raise ValueError("unsupported snapshot version")
        for entry in data["entries"]:
            if (
                type(entry["key"]) is not str
                or type(entry["codec"]) is not str
                or not entry["codec"]
                or type(entry["payload"]) is not bytes
            ):
                raise ValueError("invalid snapshot entry")
        rows = {e["key"]: Entry(**e) for e in data["entries"]}
        if self._dump(rows) != raw:
            raise ValueError("duplicate or noncanonical snapshot")
        return rows

    def _load(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            if self.path.is_symlink():
                raise ValueError("broken snapshot link")
            return {}
        return self._parse(raw)

    def read(self, key, fmt, default):
        with self._lock:
            row = self._load().get(key)
        if row is None:
            return default
        if row.codec != fmt.id:
            raise ValueError("unknown codec for key")
        return fmt.decode(row.payload)

    def write(self, key, fmt, value):
        payload = fmt.encode(value)
        if not isinstance(payload, bytes) or not fmt.id:
            raise ValueError("expected codec identifier and bytes")
        self._update(key, Entry(key, fmt.id, payload))

    def clear(self, key):
        self._update(key, None)

    def _update(self, key, entry):
        with self._lock:
            rows = self._load()
            if entry is None:
                rows.pop(key, None)
            else:
                if key in rows and rows[key].codec != entry.codec:
                    raise ValueError("unknown codec for key")
                rows[key] = entry
            raw = self._dump(rows)
            self._parse(raw)
            tmp = tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False)
            try:
                with tmp:
                    tmp.write(raw)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp.name, self.path)
                sync_directory(self.path.parent)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
