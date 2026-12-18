import asyncio
import json
import os
import socket

import pytest

from glial import GripSource, Runtime, Scope
from glial.live import Supplier


@pytest.mark.skipif(
    "GLADE_NODE" not in os.environ, reason="requires local Glade and MCP bridge"
)
def test_bridge(tmp_path):
    asyncio.run(session(tmp_path))


async def session(root):
    env = os.environ
    cli = ["node", "node_modules/tsx/dist/cli.mjs", "--tsconfig", "tsconfig.json"]
    spawn = asyncio.create_subprocess_exec
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    host = root / "host"
    config = host / "config.json"
    provision = await spawn(
        *cli, "src/provision-cli.ts", host, "ws://127.0.0.1:" + port, cwd=env["BRIDGE"]
    )
    assert await provision.wait() == 0
    node = await spawn(
        env["GLADE_NODE"],
        "--profile",
        "local",
        "--app",
        host / "assistance.glade",
        port,
        root / "data",
        cwd=root,
        env={**env, "GLADE_HOME": str(root / "home")},
    )
    runtime = Runtime()
    changed = asyncio.Event()
    value = runtime.bind(
        Scope("field", "X"),
        1,
        lambda v: changed.set() if v == 2 else None,
        source=GripSource,
    )
    supplier = Supplier("app", "workspace", "supplier", "X", {"count": value})
    bridge = None
    try:
        async with asyncio.timeout(25):
            for _ in range(100):
                if node.returncode is not None:
                    pytest.fail("node startup failed")
                try:
                    _, writer = await asyncio.open_connection("127.0.0.1", port)
                    writer.close()
                    break
                except OSError:
                    await asyncio.sleep(0.05)
            await supplier.start(config, env["WIRE"], env["ASSISTANCE"])
            bridge = await spawn(
                *cli,
                "src/cli.ts",
                config,
                env["WIRE"],
                cwd=env["BRIDGE"],
                stdin=-1,
                stdout=-1,
            )

            async def call(name, **arguments):
                message = dict(
                    jsonrpc="2.0",
                    id=1,
                    method="tools/call",
                    params=dict(name=name, arguments=arguments),
                )
                bridge.stdin.write(json.dumps(message).encode() + b"\n")
                reply = json.loads(await bridge.stdout.readline())
                return reply["result"]["structuredContent"]

            (ad,) = (await call("listSessions"))["sessions"]
            token = (await call("requestPairing", sessionKey=ad["sessionKey"]))["token"]
            assert supplier.pending[0] == token
            assert (await call("readState", token=token))["status"] == "ended"
            supplier.accept(token)
            assert (await call("pairingStatus", token=token))["status"] == "accepted"
            value.set(2)
            await changed.wait()
            assert (await call("readState", token=token))["payload"]["state"] == {
                "count": 2
            }
            await supplier.stop()
            value.close()
            value = runtime.bind(Scope("field", "Y"), 3, lambda _: None)
            supplier = Supplier("app", "workspace", "supplier", "Y", {"count": value})
            await supplier.start(config, env["WIRE"], env["ASSISTANCE"])
            for _ in range(100):
                ads = (await call("listSessions"))["sessions"]
                if len(ads) == 2:
                    break
                await asyncio.sleep(0.01)
            (fresh,) = [a for a in ads if a["sessionKey"] != ad["sessionKey"]]
            assert fresh["label"] == ad["label"]
            assert fresh["identity"]["supplier"] != ad["identity"]["supplier"]
            assert (await call("readState", token=token))["status"] != "observed"
            new = (await call("requestPairing", sessionKey=fresh["sessionKey"]))[
                "token"
            ]
            supplier.accept(new)
            assert (await call("pairingStatus", token=new))["status"] == "accepted"
            assert (await call("readState", token=new))["payload"]["state"] == {
                "count": 3
            }
            node.terminate()
            await node.wait()
            await supplier._task
            assert not supplier._active() and supplier._offer is None
            assert value.value == 3
    finally:
        await supplier.stop()
        runtime.close()
        if bridge:
            bridge.stdin.close()
            await asyncio.wait_for(bridge.wait(), 5)
        if node.returncode is None:
            node.terminate()
            await node.wait()
