# Python Glial

Use Python 3.12+ and an asyncio application loop. From this repository install
with `python -m pip install '.[grip,live]'`. Omit either extra for plain local
values or offline use. Uninstall with `python -m pip uninstall glial-py`.
The app owns its files, including after uninstall.

## Local values

```python
import asyncio
from tempfile import TemporaryDirectory
from glial import JSON, Runtime, Scope, Store

async def example(directory):
    app = Runtime(Store(directory))
    count = Scope("count", "document-X")
    view = app.bind(count, 0, print, persist=JSON)
    view.set(1)
    view.close()
    app.clear(count)  # optional, only with the scope detached
    app.close()

with TemporaryDirectory() as directory:
    asyncio.run(example(directory))
```

Runtime() keeps values in memory. A store alone never opts a binding in.
The scope contains declaration ID and concrete domain, then optional zone
and key strings (both default to None, distinct from empty). With the
generated glade-decl Python package installed, use
`Scope.from_decl(decl, domain, zone, key)` for value declarations.
Use the same source factory and persistence codec on all views of a scope.
The first binding supplies the default. Closing the last view releases its
subscription. Close old views before switching documents. Call all methods
on the owning loop. Views receive an immediate refresh and subsequent
changes. Schedule mutations after a callback with loop.call_soon.

Pass `source=GripSource` to bind for an owned grip-core-py atom and Drip.
Its set is asynchronous. Wait for the view notification before detaching
or shutting down to retain the change. Custom source factories receive
(initial, changed), return an object with set and close, and must initialize
from the supplied restored value before subscribing. Late emissions are ignored.
With no source, set is synchronous. Treat published values as immutable.
Use JSON-native values (string dictionary keys, finite numbers) with JSON,
or supply Codec("name/v1", encode_to_bytes, decode_from_bytes).

Store(directory, encoding="cbor") writes glial.values, plus a cooperating
writer lock. Choose "json" on first use for canonical Taut JSON. Use the same
encoding on restart. Each atomic rewrite reloads unrelated entries under lock.
Conflicting codec IDs fail closed. Keep the directory private and use a local
filesystem supporting locking and atomic replacement. Directory sync runs
where O_DIRECTORY is available. A post-replacement sync error may mean
the data is already visible. Check before retrying. Direct failures raise.
Source save errors reach the loop exception handler. All save failures surface on Binding.value until
a successful update. Close and rebind to reload the file. No cross-process
live invalidation or conflict resolution is provided. Last successful write wins.
Regenerate generated.py with `tautc gen src/glial/schema.py -l python --api-only -o build`,
then copy build/python/api.py into src/glial/generated.py using taut-proto 0.12.1.

## Live read-only assistance

Use a trusted, isolated local development host. The existing
glial-assistance-mcp provision-cli.ts creates config.json and assistance.glade.
Launch glade-node with a private GLADE_HOME, local profile, that app, the
configured port and private data directory. Run the bridge's cli.ts with
that config and Taut corpus/glade.ir.json. Keep config and its allocations
directory together and unchanged for the lifetime of the node. Never reset
allocations or copy a running configuration. The supplier consumes one host
route per start attempt via the bridge's exclusive allocations files.
Provision a fresh namespace and node when exhausted.

```python
from glial.live import Supplier

async def share(binding, config, wire_ir, assistance_ir, approve):
    session = Supplier("editor", "workspace", "desk", "document-X",
                       {"count": binding})
    try:
        await session.start(config, wire_ir, assistance_ir)
        while session.error is None:
            if session.pending:
                token, consumer = session.pending
                if await approve(consumer, "document-X", ["count"]):
                    session.accept(token)
                else:
                    session.decline(token)
            await asyncio.sleep(0.1)
    finally:
        await session.stop()
```

Import asyncio as above. Pass paths to config.json, Taut corpus/glade.ir.json
and glade-decl-ts src/assistance/assistance.ir.json. The application chooses
whether to start and must supply an explicit local consent UI. Cancel and
await the sharing task before changing document or eligibility. Detaching any
selected binding also revokes access. Start a new Supplier and pair again.
Sharing defaults off, works without storage, and exposes only selected JSON
scalars (integers within JavaScript's safe range). Consumer IDs are protocol
labels, not authenticated people. Keep the node and config private.
The supplier argument is a display label. Each instance gets a unique wire ID.
The bridge lists sessions for up to one hour, including stale advertisements.
Use requestPairing, pairingStatus, readState and endPairing. Offers last up to
60 seconds and grants up to five minutes within the advertisement lifetime.
No resume, execution, mutation, synchronization, ordered log replay, streams,
or collaborative text. Unlike TypeScript Glial, this stores latest values only.

## Verification

Install pytest and both extras. Run `python -m pytest`. Install glade-decl
to include its declaration test. For the real integration test set GLADE_NODE
to the executable, BRIDGE to the prepared MCP checkout with Node and tsx,
WIRE and ASSISTANCE to the two IR paths above. The test provisions a
temporary runtime and launches the node and stdio bridge on loopback.

## License

Python Glial is licensed under the [GNU Lesser General Public License, version 2.1 or later](LICENSE) (`LGPL-2.1-or-later`).
