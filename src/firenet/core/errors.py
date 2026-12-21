"""Exception types raised by the core domain model."""


class ValidationError(ValueError):
    """A domain object violates a documented invariant.

    Messages start with ``<Type>.<field>`` so a failure points at the
    offending value.
    """


class SerializationError(ValidationError):
    """Serialized data does not match the serialization contract."""
