"""Lifecycle states for the serial transport."""

from enum import StrEnum


class TransportState(StrEnum):
    """Represent the lifecycle of a transport connection."""

    CLOSED = "closed"
    OPENING = "opening"
    READY = "ready"
    DESYNCHRONIZED = "desynchronized"
    FAILED = "failed"
    CLOSING = "closing"
