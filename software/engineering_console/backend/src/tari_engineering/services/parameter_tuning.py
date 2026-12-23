"""Write control parameters once and acquire a fresh read-back snapshot."""

from collections.abc import Callable

from pydantic import ValidationError

from tari_engineering.models.control_parameters import (
    ParameterRegistry,
    ParameterSnapshot,
    ParameterUpdateRequest,
)
from tari_engineering.models.parameter_tuning import (
    ParameterReadbackComplete,
    ParameterReadbackFailed,
    ParameterTuningResult,
    ParameterWriteRejected,
    ParameterWriteUncertain,
    ReadbackFailureKind,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.parameter_update import build_set_params_command
from tari_engineering.services.parameter_discovery import ParameterDiscoveryService
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportBusyError, TransportCommandError
from tari_engineering.transport.validation import validate_timeout

# Known SET_PARAMS rejection paths in protocol 1.0 do not apply any changes.
_ATOMIC_REJECTIONS = frozenset({"INVALID_ARGUMENTS", "INVALID_STATE", "INVALID_VALUE"})


class ParameterTuningService:
    """Perform a bounded tuning operation on an externally managed transport.

    The caller must enforce session readiness, capability checks and exclusive
    ownership of the tuning workflow. The firmware enforces IDLE and its own
    configuration validation. There are no automatic write or read retries.
    """

    def __init__(self, transport: Transport, *, timeout_s: float = 3.0) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s

    async def apply(
        self,
        request: ParameterUpdateRequest,
        registry: ParameterRegistry,
        *,
        before_readback: Callable[[], None] | None = None,
    ) -> ParameterTuningResult:
        """Write once, then return the device's reported values, not the request."""
        command = build_set_params_command(request, registry)
        write = await self._transport.execute(command, timeout_s=self._timeout_s)

        # SET_PARAMS has no response data records, on success or rejection.
        if write.terminal.record_count != 0 or write.records:
            return ParameterWriteUncertain(write, "Unexpected SET_PARAMS response records")
        if not write.terminal.ok:
            if write.terminal.error_reason in _ATOMIC_REJECTIONS:
                return ParameterWriteRejected(write)
            return ParameterWriteUncertain(write, "Unrecognized SET_PARAMS rejection semantics")

        # Each transaction has its own bounded timeout. A completed WRITE
        # followed by a busy or invalid READ is not equivalent to a rejected WRITE.
        # The lifecycle owner may have revoked admission while the write
        # was pending. Do not start another transaction on that connection.
        if before_readback is not None:
            before_readback()
        discovery = ParameterDiscoveryService(self._transport, timeout_s=self._timeout_s)
        try:
            values = await discovery.get_values()
            snapshot = ParameterSnapshot(registry=registry, current=values)
        except TransportBusyError as exc:
            return ParameterReadbackFailed(write, ReadbackFailureKind.BUSY, str(exc))
        except TransportCommandError as exc:
            return ParameterReadbackFailed(write, ReadbackFailureKind.DEVICE_ERROR, str(exc))
        except (ProtocolError, ValidationError) as exc:
            return ParameterReadbackFailed(write, ReadbackFailureKind.PROTOCOL_ERROR, str(exc))

        return ParameterReadbackComplete(write, snapshot)
