import asyncio
import json
from types import SimpleNamespace

import pytest
from websockets.protocol import State

from glial import Runtime, Scope
from glial.live import Supplier, _now


def test_consent():
    async def run():
        runtime = Runtime()

        def start(doc):
            b = runtime.bind(Scope("name", doc), doc, print)
            fields = {"field": b}
            s = Supplier("app", "w", "s", doc, fields)
            fields["extra"] = b
            s._ws = SimpleNamespace(
                state=State.OPEN, transport=SimpleNamespace(abort=lambda: None)
            )
            s._ready = True
            s._expiry = _now() + 60000
            b._revokers.add(s._revoke)
            return s, b

        async def pair(s):
            r = dict(
                version=1,
                identity=s._identity,
                consumer="A",
                deadline=_now() + 10000,
                operation="offer",
            )
            offer = await s._answer(r)
            s.accept(offer["token"])
            return dict(r, operation="read", token=offer["token"], epoch=1)

        s, x = start("X")
        r = await pair(s)
        for change in (
            dict(consumer="B"),
            dict(epoch=2),
            dict(token="bad"),
            dict(operation="invoke"),
            dict(deadline=0),
        ):
            assert (await s._answer(r | change))["status"] == "refused"
        pending = asyncio.create_task(s._answer(r))
        await asyncio.sleep(0)
        x.close()
        fresh, y = start("Y")
        assert (await pending)["status"] == "refused"
        assert (await fresh._answer(r))["status"] == "refused"
        new = await pair(fresh)
        assert (await fresh._answer(r | dict(identity=fresh._identity)))[
            "status"
        ] == "refused"
        assert json.loads((await fresh._answer(new))["payload"])["state"] == {
            "field": "Y"
        }
        await fresh.stop()
        assert (await fresh._answer(new))["status"] == "refused"
        assert y.value == "Y"
        runtime.close()

    asyncio.run(run())


def test_capacity(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(dict(routes=["a", "b"], directoryShare="d", nodeUrl="unused"))
    )

    async def run():
        runtime = Runtime()
        x = runtime.bind(Scope("v", "X"), 0, print)
        for expected in ("a", "b"):
            s = Supplier("app", "w", "s", "X", {"value": x})
            with pytest.raises(FileNotFoundError):
                await s.start(config, tmp_path / "missing", None)
            assert s._share == expected
        with pytest.raises(RuntimeError, match="capacity"):
            await Supplier("app", "w", "s", "X", {"value": x}).start(config, None, None)
        x.set(7)
        assert x.value == 7
        runtime.close()

    asyncio.run(run())


def test_allocation_barriers(tmp_path, monkeypatch):
    from glial.live import _allocate

    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(dict(routes=["a", "b"], directoryShare="d", nodeUrl="unused"))
    )
    events = []

    def barrier(directory):
        events.append(directory)
        if directory == tmp_path:
            raise OSError("sync failed")

    monkeypatch.setattr("glial.live.sync_directory", barrier)
    with pytest.raises(OSError):
        _allocate(config, "X")
    assert events == [tmp_path / "allocations", tmp_path]
    monkeypatch.setattr("glial.live.sync_directory", events.append)
    assert _allocate(config, "Y")[-1] == "b"
    assert events[2:] == events[:2]
