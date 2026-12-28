"""Private validation helpers shared by the core dataclasses.

Each check raises :class:`ValidationError` with a ``<Type>.<field>`` prefix.
Runtime type checks are deliberate: values arrive from configs, traces and
(later) external APIs, where static typing gives no guarantee.
"""

import math
import re
import sys
from collections.abc import Iterable

from firenet.core.errors import ValidationError

# Identifiers are ASCII so traces stay portable and diff-friendly.
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


def fail(owner: str, field: str, message: str) -> ValidationError:
    return ValidationError(f"{owner}.{field}: {message}")


def check_identifier(owner: str, field: str, value: object) -> None:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise fail(
            owner,
            field,
            f"expected 1-64 chars [A-Za-z0-9_.-] starting alphanumeric, got {type(value).__name__}",
        )


def check_optional_identifier(owner: str, field: str, value: object) -> None:
    if value is not None:
        check_identifier(owner, field, value)


def check_real(
    owner: str,
    field: str,
    value: object,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    exclusive_minimum: bool = False,
) -> None:
    """Check a finite real number (``int`` or ``float``, never ``bool``)."""
    if type(value) is not int and type(value) is not float:
        raise fail(owner, field, f"expected a real number, got {type(value).__name__}")
    if isinstance(value, int) and (abs(value) > sys.float_info.max or float(value) != value):
        raise fail(owner, field, "integer cannot be represented exactly as a float")
    if not math.isfinite(value):
        raise fail(owner, field, f"must be finite, got {value!r}")
    if minimum is not None:
        if exclusive_minimum and value <= minimum:
            raise fail(owner, field, f"must be > {minimum}, got {value!r}")
        if not exclusive_minimum and value < minimum:
            raise fail(owner, field, f"must be >= {minimum}, got {value!r}")
    if maximum is not None and value > maximum:
        raise fail(owner, field, f"must be <= {maximum}, got {value!r}")


def check_optional_real(
    owner: str,
    field: str,
    value: object,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> None:
    if value is not None:
        check_real(owner, field, value, minimum=minimum, maximum=maximum)


def check_int(owner: str, field: str, value: object, *, minimum: int | None = None) -> None:
    if type(value) is not int:
        raise fail(owner, field, f"expected an int, got {type(value).__name__}")
    try:
        str(value)
    except ValueError as exc:
        raise fail(owner, field, "integer exceeds decimal conversion limit") from exc
    if minimum is not None and value < minimum:
        raise fail(owner, field, f"must be >= {minimum}, got {value!r}")


def check_utf8(owner: str, field: str, value: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise fail(owner, field, "invalid Unicode") from exc


def check_instance(owner: str, field: str, value: object, expected: type) -> None:
    if type(value) is not expected:
        raise fail(owner, field, f"expected {expected.__name__}, got {type(value).__name__}")


def check_tuple_of(owner: str, field: str, value: object, item_type: type) -> None:
    """Collections are tuples so that every domain object stays immutable."""
    if type(value) is not tuple:
        raise fail(owner, field, f"expected a tuple, got {type(value).__name__}")
    for index, item in enumerate(value):
        if type(item) is not item_type:
            raise fail(
                owner,
                f"{field}[{index}]",
                f"expected {item_type.__name__}, got {type(item).__name__}",
            )


def check_unique(owner: str, field: str, ids: Iterable[str]) -> None:
    seen: set[str] = set()
    for identifier in ids:
        if identifier in seen:
            raise fail(owner, field, f"duplicate identifier {identifier!r}")
        seen.add(identifier)
