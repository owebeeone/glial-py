import asyncio
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from glial import JSON, Codec, GripSource, Runtime, Scope, Store

X = Scope("a", "X")
Y = Scope("a", "Y")


@pytest.mark.parametrize("encoding", ["json", "cbor"])
def test_restart(tmp_path, encoding):
    async def run():
        opaque = Codec("raw/v2", bytes, bytes)
        store = Store(tmp_path, encoding)
        store.write(Y.address(), opaque, b"\x00\xff")
        app = Runtime(store)
        a, b = [], []
        changed = asyncio.Event()

        def notify(v):
            a.append(v)
            if v == 3:
                changed.set()

        first = app.bind(X, 1, notify, persist=JSON, source=GripSource)
        other = app.bind(X, 0, b.append, persist=JSON, source=GripSource)
        first.set(3)
        await asyncio.wait_for(changed.wait(), 3)
        assert a == b == [1, 3]
        first.close()
        assert other.value == 3
        app.bind(Scope("a", "X", ""), 1, a.append).set(9)
        app.close()
        restored = Runtime(Store(tmp_path, encoding))
        view = restored.bind(X, 0, b.append, persist=JSON, source=GripSource)
        await asyncio.sleep(0.02)
        assert view.value == 3 and b == [1, 3, 3]
        assert restored.bind(Scope("a", "X", ""), 0, a.append).value == 0
        with pytest.raises(ValueError):
            restored.bind(Y, None, a.append, persist=JSON)
        assert restored.bind(Y, None, a.append, persist=opaque).value == b"\x00\xff"
        view.close()
        restored.clear(X)
        assert store.read(X.address(), JSON, 0) == 0
        restored.close()

    asyncio.run(run())


def test_late():
    class Source:
        def __init__(self, initial, receive):
            self.receive = receive
            sources.append(self)

        def close(self):
            self.closed = True

    sources = []

    async def run():
        app = Runtime()
        values = []
        x = app.bind(X, 0, values.append, source=Source)
        sources[0].receive(9)
        x.close()
        assert sources[0].closed
        app.bind(Y, 1, values.append, source=Source)
        app.bind(X, 2, values.append, source=Source)
        await asyncio.sleep(0)
        assert values == [0, 1, 0]
        app.close()

    asyncio.run(run())


def test_failure(tmp_path, monkeypatch):
    store = Store(tmp_path, "json")
    store.write("a", JSON, 1)
    raw = store.path.read_bytes()
    with monkeypatch.context() as patch:

        def fail(*args):
            raise OSError("interrupted")

        patch.setattr(os, "replace", fail)
        with pytest.raises(OSError):
            store.write("a", JSON, 2)
    assert store.path.read_bytes() == raw
    store.write("a", JSON, 3)
    assert store.read("a", JSON, 0) == 3
    for bad in (raw[:-2], raw.replace(b'"version":"1"', b'"version":"2"')):
        store.path.write_bytes(bad)
        with pytest.raises(ValueError):
            store.write("a", JSON, 4)
        assert store.path.read_bytes() == bad


def test_concurrent(tmp_path):
    def write(n):
        Store(tmp_path).write(str(n), JSON, n)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(write, range(12)))
    assert [Store(tmp_path).read(str(n), JSON, None) for n in range(12)] == list(
        range(12)
    )


def test_declaration():
    api = pytest.importorskip("glade_decl.api")
    decl = api.BindingDecl(
        api.GladeId("a"),
        api.Shape.value,
        api.Authority.share,
        None,
        api.DomainAnchor.document,
        api.ZoneKind.commons,
        api.Retention(api.RetentionPolicy.latest, None),
    )
    assert Scope.from_decl(decl, "X") == X
    decl.shape = api.Shape.log
    with pytest.raises(ValueError):
        Scope.from_decl(decl, "X")


@pytest.mark.parametrize("encoding", ["cbor", "json"])
def test_nested(tmp_path, encoding):
    async def run():
        seen = []
        app = Runtime(Store(tmp_path, encoding))
        b = app.bind(X, {"x": 1}, seen.append, persist=JSON)
        b.set({"x": True})
        assert len(seen) == 2 and seen[-1]["x"] is True
        app.close()
        assert Store(tmp_path, encoding).read(X.address(), JSON, None)["x"] is True

    asyncio.run(run())


def test_uncertain_retry(tmp_path, monkeypatch):
    def fail(path):
        raise OSError("directory sync")

    async def run():
        app = Runtime(Store(tmp_path))
        b = app.bind(X, 0, print, persist=JSON)
        b.set(1)
        with monkeypatch.context() as patch:
            patch.setattr("glial.storage.sync_directory", fail)
            with pytest.raises(OSError):
                b.set(2)
        assert Store(tmp_path).read(X.address(), JSON, None) == 2
        b.set(1)
        app.close()
        assert Store(tmp_path).read(X.address(), JSON, None) == 1

    asyncio.run(run())


def test_bad_types(tmp_path):
    store = Store(tmp_path, "json")
    raw = b'{"entries":[{"codec":42,"key":"a","payload":""}],"version":"1"}'
    store.path.write_bytes(raw)
    with pytest.raises(ValueError):
        store.write("b", JSON, 1)
    assert store.path.read_bytes() == raw


@pytest.mark.parametrize("encoding", ["json", "cbor"])
def test_snapshot_from_taut_0101(tmp_path, encoding):
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / f"values-0.10.1.{encoding}"
    snapshot = tmp_path / "glial.values"
    snapshot.write_bytes(fixture.read_bytes())
    store = Store(tmp_path, encoding)
    key = Scope("test", "A", None, "").address()
    value = store.read(key, JSON, None)
    assert value == {"list": [1, False, "hello"]}
    store.write(key, JSON, value)
    assert snapshot.read_bytes() == fixture.read_bytes()
