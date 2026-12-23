"""Immutable application outcomes of a parameter write and read-back."""

from dataclasses import dataclass
from enum import StrEnum

from tari_engineering.models.control_parameters import ParameterSnapshot
from tari_engineering.transport.response import TransactionResponse


@dataclass(frozen=True)
class ParameterWriteRejected:
    """The firmware explicitly rejected the write without applying it."""

    write_response: TransactionResponse


@dataclass(frozen=True)
class ParameterWriteUncertain:
    """The write response violates the known application contract."""

    write_response: TransactionResponse
    reason: str


@dataclass(frozen=True)
class ParameterReadbackComplete:
    """The write was acknowledged and a complete observed snapshot was acquired."""

    write_response: TransactionResponse
    snapshot: ParameterSnapshot


class ReadbackFailureKind(StrEnum):
    BUSY = "BUSY"
    DEVICE_ERROR = "DEVICE_ERROR"
    PROTOCOL_ERROR = "PROTOCOL_ERROR"


@dataclass(frozen=True)
class ParameterReadbackFailed:
    """The write was acknowledged, but the observed values are unavailable."""

    write_response: TransactionResponse
    kind: ReadbackFailureKind
    message: str


type ParameterTuningResult = (
    ParameterWriteRejected
    | ParameterWriteUncertain
    | ParameterReadbackComplete
    | ParameterReadbackFailed
)
