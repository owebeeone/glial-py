"""Loop-owned value bindings. All public calls run on the application loop."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field

from .storage import JSON, Codec, Store


@dataclass(frozen=True)
class Scope:
    declaration: str
    domain: str
    zone: str | None = None
    key: str | None = None

    def __post_init__(self):
        if (
            not self.declaration
            or not self.domain
            or any(type(v) is not str for v in (self.declaration, self.domain))
            or any(v is not None and type(v) is not str for v in (self.zone, self.key))
        ):
            raise ValueError("invalid scope")

    @classmethod
    def from_decl(cls, decl, domain, zone=None, key=None):
        from glade_decl.api import Shape

        if decl.shape is not Shape.value:
            raise ValueError("only value declarations are supported")
        return cls(decl.glade_id.id, domain, zone, key)

    def address(self):
        return json.dumps(
            [self.declaration, self.domain, self.zone, self.key],
            separators=(",", ":"),
            ensure_ascii=False,
        )


@dataclass(eq=False)
class _Cell:
    value: object
    fmt: Codec | None
    factory: Callable | None
    views: dict = field(default_factory=dict)
    source: object = None
    error: Exception | None = None


def _same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


class Runtime:
    def __init__(self, store: Store | None = None):
        self._loop = asyncio.get_running_loop()
        self._store = store
        self._cells = {}
        self._memory = {}
        self._closed = False
        self._notifying = False

    def _check(self):
        if self._closed or asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("closed or wrong loop")
        if self._notifying:
            raise RuntimeError("schedule mutations after notification")

    def bind(self, scope: Scope, default, view, *, persist=None, source=None):
        self._check()
        cell = self._cells.get(scope)
        if cell is None:
            if persist is not None:
                if self._store is None:
                    raise ValueError("persistence requires a store")
                default = self._store.read(scope.address(), persist, default)
            else:
                default = self._memory.get(scope, default)
            cell = _Cell(default, persist, source)
            if source is not None:

                def changed(value):
                    self._loop.call_soon_threadsafe(self._receive, scope, cell, value)

                cell.source = source(default, changed)
            self._cells[scope] = cell
        elif cell.fmt != persist or cell.factory is not source:
            raise ValueError("conflicting binding")
        handle = Binding(self, scope, cell)
        cell.views[handle] = view
        try:
            self._notifying = True
            view(cell.value)
        except BaseException:
            self._detach(handle)
            raise
        finally:
            self._notifying = False
        return handle

    def _receive(self, scope, cell, value):
        if self._cells.get(scope) is not cell:
            return
        try:
            self._publish(scope, cell, value)
        except Exception as exc:
            cell.error = exc
            self._loop.call_exception_handler(
                dict(message="Glial save failed", exception=exc)
            )

    def _publish(self, scope, cell, value):
        if cell.error is None and _same(value, cell.value):
            return
        if cell.fmt is not None:
            try:
                self._store.write(scope.address(), cell.fmt, value)
            except Exception as exc:
                # Replacement can precede a failing directory sync.
                cell.error = exc
                raise
        cell.error = None
        cell.value = value
        self._notifying = True
        try:
            for view in tuple(cell.views.values()):
                try:
                    view(value)
                except Exception as exc:
                    self._loop.call_exception_handler(
                        dict(message="Glial view failed", exception=exc)
                    )
        finally:
            self._notifying = False

    def _detach(self, handle):
        cell = handle._cell
        if handle not in cell.views:
            return
        for revoke in tuple(handle._revokers):
            revoke()
        del cell.views[handle]
        if not cell.views:
            if cell.fmt is None:
                self._memory[handle.scope] = cell.value
            del self._cells[handle.scope]
            if cell.source is not None:
                cell.source.close()

    def clear(self, scope):
        self._check()
        if scope in self._cells:
            raise RuntimeError("detach before clearing")
        self._memory.pop(scope, None)
        if self._store is not None:
            self._store.clear(scope.address())

    def close(self):
        if self._closed:
            return
        self._check()
        self._closed = True
        errors = []
        for cell in list(self._cells.values()):
            for handle in list(cell.views):
                try:
                    self._detach(handle)
                except Exception as exc:
                    errors.append(exc)
        if errors:
            raise ExceptionGroup("shutdown failures", errors)


class Binding:
    def __init__(self, runtime, scope, cell):
        self._runtime, self._scope, self._cell = runtime, scope, cell
        self._revokers = set()

    @property
    def scope(self):
        return self._scope

    @property
    def value(self):
        if self not in self._cell.views:
            raise RuntimeError("detached")
        if self._cell.error:
            raise self._cell.error
        return self._cell.value

    def set(self, value):
        self._runtime._check()
        if self not in self._cell.views:
            raise RuntimeError("detached")
        if self._cell.source is None:
            self._runtime._publish(self.scope, self._cell, value)
        else:
            self._cell.source.set(value)

    def close(self):
        if self in self._cell.views:
            self._runtime._check()
            self._runtime._detach(self)


class GripSource:
    """Own a real atom and a single Drip subscription per live scope."""

    def __init__(self, initial, changed):
        from grip_core import GripRegistry, Grok, create_atom_value_tap

        registry = GripRegistry()
        grip = registry.add("value", initial)
        self._grok = Grok(registry)
        try:
            self.tap = create_atom_value_tap(grip, initial=initial)
            self._grok.main_home_context.register_tap(self.tap)
            self.drip = self._grok.query(grip, self._grok.main_presentation_context)
            self._off = self.drip.subscribe(changed)
        except BaseException:
            self._grok.close()
            raise

    def set(self, value):
        self.tap.set(value)

    def close(self):
        try:
            self._off()
        finally:
            self._grok.close()


__all__ = ["Binding", "Codec", "GripSource", "JSON", "Runtime", "Scope", "Store"]
