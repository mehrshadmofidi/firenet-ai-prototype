"""Serialization contract for every core domain object.

Contract (schema version 1):

- ``to_json_dict`` / ``from_json_dict``: one JSON object per dataclass,
  with exactly its fields; unknown or missing keys are rejected. Enums are
  stored by value, tuples as lists, ``float`` fields as JSON floats (``-0.0``
  is stored as ``0.0``). Non-finite numbers are rejected. Decoding
  re-runs every constructor invariant.
- ``dumps`` / ``loads``: a canonical JSON text with an envelope
  ``{"schema_version": 1, "type": <class name>, "data": {...}}``, keys
  sorted, no insignificant whitespace, UTF-8. Duplicate keys, ``NaN`` and
  ``Infinity`` are rejected when loading.
- ``fingerprint``: ``"sha256:" + hex digest`` of ``dumps(obj)``. Equal
  objects have equal fingerprints.

The encoders are driven by each dataclass's type hints, so a new domain
type serializes correctly only if its field types are among those listed in
``_encode``. An unsupported type raises ``TypeError`` (a programming error,
not bad data).
"""

import dataclasses
import hashlib
import json
import math
import types
import typing
from collections.abc import Mapping
from enum import Enum
from typing import Any, Final, cast

from firenet.core._checks import check_int, check_real, check_utf8
from firenet.core.errors import SerializationError, ValidationError

type JSONValue = bool | int | float | str | list[JSONValue] | dict[str, JSONValue] | None
type EventPayload = Mapping[str, object]
type JSONObject = dict[str, JSONValue]

SCHEMA_VERSION: Final = 1
_ENVELOPE_KEYS: Final = frozenset({"schema_version", "type", "data"})


def _canonical_float(value: float) -> float:
    return float(value) + 0.0  # also turns -0.0 into 0.0


def normalize_json(value: object, path: str = "$") -> JSONValue:
    try:
        return _normalize(value, path)
    except (ValidationError, RecursionError) as exc:
        raise SerializationError(f"{path}: invalid JSON value: {exc}") from exc


def _normalize(value: object, path: str, depth: int = 0) -> JSONValue:
    """Validate ``value`` as JSON-compatible and return a plain deep copy.

    Enum members become their values, tuples become lists, and non-finite
    floats or non-string keys are rejected.
    """
    if depth > 100:
        raise SerializationError("payload exceeds 100 nesting levels")
    if isinstance(value, Enum):
        return _normalize(value.value, path, depth + 1)
    if type(value) is str:
        check_utf8("JSON", path, value)
        return value
    if value is None or isinstance(value, bool):
        return value
    if type(value) is int:
        check_int("JSON", path, value)
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SerializationError(f"{path}: non-finite number {value!r}")
        return _canonical_float(value)
    if isinstance(value, list | tuple):
        return [_normalize(item, f"{path}[{i}]", depth + 1) for i, item in enumerate(value)]
    if isinstance(value, Mapping):
        result: dict[str, JSONValue] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise SerializationError(f"{path}: object key {key!r} is not a string")
            check_utf8("JSON", path, key)
            result[key] = _normalize(item, f"{path}.{key}", depth + 1)
        return result
    raise SerializationError(f"{path}: {type(value).__name__} is not JSON-compatible")


_FIELD_HINTS: dict[type, tuple[tuple[str, Any], ...]] = {}


def _field_hints(cls: type) -> tuple[tuple[str, Any], ...]:
    """Resolved ``(name, type hint)`` pairs of a dataclass's init fields, cached."""
    cached = _FIELD_HINTS.get(cls)
    if cached is None:
        if not dataclasses.is_dataclass(cls):
            raise TypeError(f"{cls.__name__} is not a dataclass")
        hints = typing.get_type_hints(cls)
        cached = tuple((f.name, hints[f.name]) for f in dataclasses.fields(cls) if f.init)
        _FIELD_HINTS[cls] = cached
    return cached


def _optional_inner(hint: Any) -> Any | None:
    """Return ``T`` for ``T | None``, else ``None``."""
    if typing.get_origin(hint) not in (types.UnionType, typing.Union):
        return None
    args = [a for a in typing.get_args(hint) if a is not type(None)]
    if len(args) != 1 or len(typing.get_args(hint)) != 2:
        raise TypeError(f"only 'T | None' unions are supported, got {hint!r}")
    return args[0]


def to_json_dict(obj: object) -> JSONObject:
    """Encode a core dataclass instance as a JSON object."""
    if isinstance(obj, type) or not dataclasses.is_dataclass(obj):
        raise TypeError(f"expected a dataclass instance, got {type(obj).__name__}")
    return {name: _encode(getattr(obj, name), hint, name) for name, hint in _field_hints(type(obj))}


def _encode(value: object, hint: Any, path: str) -> JSONValue:
    if hint is EventPayload or hint is JSONObject:
        return normalize_json(value, path)
    inner = _optional_inner(hint)
    if inner is not None:
        return None if value is None else _encode(value, inner, path)
    if typing.get_origin(hint) is tuple:
        item_hint = typing.get_args(hint)[0]
        items = cast(tuple[object, ...], value)
        return [_encode(item, item_hint, f"{path}[{i}]") for i, item in enumerate(items)]
    if isinstance(hint, type):
        if issubclass(hint, Enum):
            return normalize_json(cast(Enum, value).value, path)
        if dataclasses.is_dataclass(hint):
            return to_json_dict(value)
        if hint is float:
            return _canonical_float(cast(float, value))
        if hint in (int, str, bool):
            return normalize_json(value, path)
    raise TypeError(f"{path}: unsupported field type {hint!r}")


def from_json_dict[T](cls: type[T], data: object, path: str = "$") -> T:
    """Decode a JSON object into ``cls``, re-checking every invariant."""
    if not isinstance(data, Mapping):
        raise SerializationError(f"{path}: expected an object, got {type(data).__name__}")
    if any(type(key) is not str for key in data):
        raise SerializationError(f"{path}: expected string keys")
    hints = _field_hints(cls)
    expected = {name for name, _ in hints}
    unknown = sorted(set(data) - expected)
    missing = sorted(expected - set(data))
    if unknown:
        raise SerializationError(f"{path}: unknown field(s) {unknown} for {cls.__name__}")
    if missing:
        raise SerializationError(f"{path}: missing field(s) {missing} for {cls.__name__}")
    kwargs = {name: _decode(data[name], hint, f"{path}.{name}") for name, hint in hints}
    return cls(**kwargs)


def _decode(value: object, hint: Any, path: str) -> object:
    if hint is EventPayload or hint is JSONObject:
        if not isinstance(value, Mapping):
            raise SerializationError(f"{path}: expected an object")
        return normalize_json(value, path)
    inner = _optional_inner(hint)
    if inner is not None:
        return None if value is None else _decode(value, inner, path)
    if typing.get_origin(hint) is tuple:
        if not isinstance(value, list):
            raise SerializationError(f"{path}: expected an array")
        item_hint = typing.get_args(hint)[0]
        return tuple(_decode(item, item_hint, f"{path}[{i}]") for i, item in enumerate(value))
    if isinstance(hint, type):
        if issubclass(hint, Enum):
            raw_type: type = int if issubclass(hint, int) else str
            if type(value) is not raw_type:
                raise SerializationError(f"{path}: expected {raw_type.__name__} enum value")
            try:
                return hint(value)
            except ValueError:
                raise SerializationError(
                    f"{path}: {value!r} is not a valid {hint.__name__}"
                ) from None
        if dataclasses.is_dataclass(hint):
            return from_json_dict(hint, value, path)
        if hint is float:
            try:
                check_real("JSON", path, value)
            except ValidationError as exc:
                raise SerializationError(str(exc)) from exc
            return float(cast(float, value))
        if hint in (int, str, bool):
            if type(value) is not hint:
                raise SerializationError(f"{path}: expected {hint.__name__}")
            return value
    raise TypeError(f"{path}: unsupported field type {hint!r}")


def to_envelope(obj: object) -> JSONObject:
    """Wrap ``obj`` with its schema version and type name."""
    return {"schema_version": SCHEMA_VERSION, "type": type(obj).__name__, "data": to_json_dict(obj)}


def from_envelope[T](data: object, *allowed: type[T]) -> T:
    """Decode an envelope whose ``type`` is one of ``allowed``."""
    if not isinstance(data, Mapping) or set(data) != _ENVELOPE_KEYS:
        raise SerializationError(f"envelope must have exactly the keys {sorted(_ENVELOPE_KEYS)}")
    version = data["schema_version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise SerializationError(f"unsupported schema_version {version!r}")
    by_name = {cls.__name__: cls for cls in allowed}
    cls = by_name.get(data["type"]) if isinstance(data["type"], str) else None
    if cls is None:
        raise SerializationError(f"type {data['type']!r} is not one of {sorted(by_name)}")
    return from_json_dict(cls, data["data"], "$.data")


def dumps(obj: object) -> str:
    """Canonical JSON text of ``obj`` in its envelope."""
    return json.dumps(
        to_envelope(obj),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _reject_constant(token: str) -> object:
    raise SerializationError(f"non-finite number {token} is not allowed")


def _reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise SerializationError(f"duplicate key {key!r}")
        result[key] = value
    return result


def loads[T](text: str, *allowed: type[T]) -> T:
    """Parse canonical (or any valid) JSON text produced by :func:`dumps`."""
    try:
        data = json.loads(
            text, parse_constant=_reject_constant, object_pairs_hook=_reject_duplicates
        )
    except SerializationError:
        raise
    except (ValueError, RecursionError, TypeError) as exc:
        raise SerializationError(f"invalid JSON: {exc}") from exc
    return from_envelope(data, *allowed)


def fingerprint(obj: object) -> str:
    """Stable content hash of ``obj``: ``"sha256:<hex>"``."""
    return "sha256:" + hashlib.sha256(dumps(obj).encode("utf-8")).hexdigest()
