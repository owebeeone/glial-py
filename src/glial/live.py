"""Opt-in, single-generation assistance on a dedicated Glade connection."""

import asyncio
import hashlib
import json
import math
import os
import time
from pathlib import Path
from uuid import uuid4

from taut.ir.load import schema_from_json
from taut.wire import codec
from websockets.asyncio.client import connect
from websockets.protocol import State

from . import Binding
from .storage import json_bytes, sync_directory

SERVICE = "assistance.session.v1"
DIRECTORY = "assistance.directory.v1"
CAPS = {"version": "1", "actions": {}}
TAGS = {
    0: "Hello",
    1: "Welcome",
    2: "Subscribe",
    4: "Ops",
    5: "Heads",
    6: "ExchangeReq",
    7: "ExchangeRes",
    12: "Error",
}


def _now():
    return time.time_ns() // 1_000_000


def _allocate(config, generation):
    path = Path(config).resolve()
    host = json.loads(path.read_bytes())
    root = path.parent / "allocations"
    root.mkdir(exist_ok=True)
    routes = host["routes"]
    if len(set(routes)) != len(routes):
        raise ValueError("duplicate routes")
    for i, route in enumerate(routes):
        try:
            with (root / f"{i}.json").open("xb") as f:
                f.write(json_bytes(dict(generation=generation)))
                f.flush()
                os.fsync(f.fileno())
        except FileExistsError:
            continue
        sync_directory(root)
        sync_directory(root.parent)
        return host["nodeUrl"], host["directoryShare"], route
    raise RuntimeError("route capacity exhausted, provision a fresh runtime")


def _result(status, data=None, token=None, epoch=None, expires=None):
    return dict(
        status=status,
        payload=json_bytes(data),
        token=token,
        epoch=epoch,
        expires=expires,
        reason=None,
    )


class Supplier:
    def __init__(self, application, workspace, supplier, document, fields):
        self._fields = dict(fields)
        if not self._fields or not all(
            type(s) is str and s
            for s in (application, workspace, supplier, document, *self._fields)
        ):
            raise ValueError("nonempty identity and fields required")
        for binding in self._fields.values():
            if type(binding) is not Binding or binding.scope.domain != document:
                raise ValueError("expected bindings for this document")
            binding._runtime._check()
            self._scalar(binding.value)
        # A stable ID asks the MCP bridge to resume an older grant.
        self._label = supplier
        self._identity = dict(
            application=application,
            workspace=workspace,
            supplier=f"{supplier}-{uuid4()}",
            generation=str(uuid4()),
        )
        self._ws = self._task = self._offer = None
        self._used = self._ready = False
        self._epoch = self._seq = 0
        self._expiry = 0
        self.error = None

    @staticmethod
    def _scalar(v):
        if (
            v is None
            or type(v) in (str, bool)
            or (type(v) is float and math.isfinite(v))
            or (type(v) is int and abs(v) < 2**53)
        ):
            return v
        raise ValueError("only JSON scalars supported")

    def _active(self):
        return self._ready and self._ws.state is State.OPEN and _now() < self._expiry

    @property
    def pending(self):
        if (
            self._active()
            and self._offer
            and self._offer[2] == 0
            and _now() < self._offer[3]
        ):
            return self._offer[:2]
        return None

    def accept(self, token):
        if self.pending is None or self.pending[0] != token:
            raise ValueError("no matching pending request")
        self._epoch += 1
        self._offer = (
            token,
            self._offer[1],
            self._epoch,
            min(self._expiry, _now() + 300000),
        )

    def decline(self, token):
        if self.pending and self.pending[0] == token:
            self._offer = None

    def _allowed(self, r):
        return (
            self._active()
            and r["version"] == 1
            and r["identity"] == self._identity
            and r["consumer"]
            and _now() < r["deadline"]
        )

    async def _answer(self, r):
        if not self._allowed(r):
            return _result("refused")
        if self._offer and _now() >= self._offer[3]:
            self._offer = None
        op = r["operation"]
        if op == "offer":
            if self._offer:
                return _result("busy")
            self._offer = (
                str(uuid4()),
                r["consumer"],
                0,
                min(r["deadline"], _now() + 60000),
            )
        elif not self._offer or (r["token"], r["consumer"]) != self._offer[:2]:
            return _result("refused")
        offer = self._offer
        token, _, epoch, expires = offer
        if op in ("offer", "status"):
            return _result(
                "accepted" if epoch else "pending",
                dict(capabilities=CAPS),
                token,
                epoch,
                expires,
            )
        if op == "end":
            self._offer = None
            return _result("ended", token=token)
        if op != "read" or not epoch or epoch != r["epoch"]:
            return _result("refused")
        state = {name: self._scalar(b.value) for name, b in self._fields.items()}
        await asyncio.sleep(0)
        if not self._allowed(r) or self._offer is not offer or _now() >= expires:
            return _result("refused")
        self._seq += 1
        return _result(
            "observed", dict(state=state, revision=str(self._seq), sequence=self._seq)
        )

    def _revoke(self):
        self._ready = False
        self._offer = None
        for b in self._fields.values():
            b._revokers.discard(self._revoke)
        if self._ws is not None:
            self._ws.transport.abort()

    async def stop(self):
        self._used = True
        self._revoke()
        if self._task:
            await self._task

    async def _send(self, tag, **fields):
        await self._ws.send(bytes([tag]) + codec.encode(self._wire, TAGS[tag], fields))

    async def _recv(self, expected):
        raw = await self._ws.recv()
        if not isinstance(raw, bytes) or not raw or raw[0] != expected:
            raise ValueError(f"expected {TAGS[expected]}, got {raw[:1]!r}")
        return codec.decode(self._wire, TAGS[expected], raw[1:])

    async def start(self, config, wire_ir, assistance_ir):
        if self._used:
            raise RuntimeError("construct a fresh supplier")
        self._used = True
        origin = self._identity["generation"]
        url, directory, self._share = _allocate(config, origin)
        self._wire = schema_from_json(json.loads(Path(wire_ir).read_bytes()))
        self._schema = schema_from_json(json.loads(Path(assistance_ir).read_bytes()))
        self._expiry = _now() + 3600000
        advert = codec.encode(
            self._schema,
            "AssistanceAdvertisement",
            dict(
                version=1,
                identity=self._identity,
                share=self._share,
                label=self._label,
                capabilities=json_bytes(CAPS),
                expires=self._expiry,
            ),
        )
        op = dict(
            share=directory,
            glade_id=DIRECTORY,
            key=b"",
            origin=origin,
            seq=0,
            prev=None,
            lamport=1,
            refs=[],
            shape="log",
            payload=advert,
        )
        try:
            for binding in self._fields.values():
                binding._runtime._check()
                self._scalar(binding.value)
                binding._revokers.add(self._revoke)
            async with asyncio.timeout(10):
                self._ws = await connect(url, proxy=None)
                if not all(self._revoke in b._revokers for b in self._fields.values()):
                    raise RuntimeError("revoked during startup")
                await self._send(
                    0,
                    session=origin,
                    protocol=1,
                    principal="owner",
                    capability=None,
                    heads=[],
                )
                welcome = await self._recv(1)
                if welcome["protocol"] != 1:
                    raise ValueError("wrong protocol")
                await self._send(
                    2, share=self._share, glade_id=SERVICE, key=None, **{"from": None}
                )
                streams = (await self._recv(5))["streams"]
                if (
                    len(streams) != 1
                    or streams[0]["share"] != self._share
                    or streams[0]["glade_id"] != SERVICE
                ):
                    raise ValueError("subscription refused")
                await self._send(4, ops=[op], pri=None)
                ack = await self._recv(12)
                if (
                    ack["code"] != "ok"
                    or ack["corr"]
                    != hashlib.sha256(codec.encode(self._wire, "Op", op)).hexdigest()
                ):
                    raise ValueError("advertisement refused")
                if not all(self._revoke in b._revokers for b in self._fields.values()):
                    raise RuntimeError("revoked during startup")
                self._ready = True
                self._task = asyncio.create_task(self._serve())
        except BaseException:
            self._revoke()
            raise

    async def _serve(self):
        try:
            while self._active():
                req = await asyncio.wait_for(
                    self._recv(6), (self._expiry - _now()) / 1000
                )
                if req["share"] != self._share or req["glade_id"] != SERVICE:
                    raise ValueError("misrouted exchange")
                try:
                    if len(req["payload"]) > 65536:
                        raise ValueError("oversized")
                    answer = await self._answer(
                        codec.decode(self._schema, "AssistanceRequest", req["payload"])
                    )
                except Exception:
                    answer = _result("invalid")
                if self._active():
                    await self._send(
                        7,
                        corr=req["corr"],
                        ok=True,
                        error=None,
                        payload=codec.encode(self._schema, "AssistanceResult", answer),
                    )
        except Exception as exc:
            if self._ready:
                self.error = exc
        finally:
            self._revoke()
