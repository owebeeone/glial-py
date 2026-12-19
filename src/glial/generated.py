"""GENERATED native Python types — do not edit."""
# Generator build: python-oneof-reference.1; descriptor=1; codec=1; owner=taut.python.foundation
from __future__ import annotations
from dataclasses import dataclass as _taut_dataclass, field as _taut_field
from enum import Enum as _taut_Enum
from typing import ClassVar as _taut_ClassVar
try:
    from taut.contracts import require_contract as _taut_require_contract
    _taut_require_contract(artifact='schema_32ebacf6af84c390', descriptor=1, codec=1, capabilities=('descriptors.v1', 'codec.v1', 'oneof.v1'), generator='python-oneof-reference.1')
    from taut import facts as _taut_facts
    from taut.descriptors import publish as _taut_publish, MessageDescriptor as _taut_MessageDescriptor
except ImportError as _taut_error:
    raise ImportError('schema_32ebacf6af84c390: compatible taut foundation required (owner=taut.python.foundation, descriptor=1, codec=1); supply compatible runtime and regenerate/rebind artifacts') from _taut_error

@_taut_dataclass(slots=True)
class Entry:
    DESCRIPTOR: _taut_ClassVar[_taut_MessageDescriptor]
    key: str
    codec: str
    payload: bytes

@_taut_dataclass(slots=True)
class Snapshot:
    DESCRIPTOR: _taut_ClassVar[_taut_MessageDescriptor]
    version: int
    entries: list[Entry]

SCHEMA = _taut_facts.freeze_schema(_taut_facts.Schema(enums={}, messages={'Entry': _taut_facts.MessageDef(name='Entry', fields=(_taut_facts.FieldDef(name='key', tag=1, type=_taut_facts.Scalar(kind='str'), optional=False, transient=False, merge=None, options={}, oneof=None, cases=()), _taut_facts.FieldDef(name='codec', tag=2, type=_taut_facts.Scalar(kind='str'), optional=False, transient=False, merge=None, options={}, oneof=None, cases=()), _taut_facts.FieldDef(name='payload', tag=3, type=_taut_facts.Scalar(kind='bytes'), optional=False, transient=False, merge=None, options={}, oneof=None, cases=())), reserved_tags=(), reserved_names=(), next_id=4, options={}), 'Snapshot': _taut_facts.MessageDef(name='Snapshot', fields=(_taut_facts.FieldDef(name='version', tag=1, type=_taut_facts.Scalar(kind='int'), optional=False, transient=False, merge=None, options={}, oneof=None, cases=()), _taut_facts.FieldDef(name='entries', tag=2, type=_taut_facts.ListOf(elem=_taut_facts.MsgRef(name='Entry')), optional=False, transient=False, merge=None, options={}, oneof=None, cases=())), reserved_tags=(), reserved_names=(), next_id=3, options={})}, services={}, extensions=(), options={}))
SCHEMA_DESCRIPTOR, BINDING = _taut_publish(
    SCHEMA, {'Entry': Entry, 'Snapshot': Snapshot},
    {},
    identity='schema_32ebacf6af84c390', ir_version=2, external=(),
    attributes={'Entry': {'key': 'key', 'codec': 'codec', 'payload': 'payload'}, 'Snapshot': {'version': 'version', 'entries': 'entries'}})

__all__ = ['Entry', 'Snapshot', 'SCHEMA', 'SCHEMA_DESCRIPTOR', 'BINDING']
