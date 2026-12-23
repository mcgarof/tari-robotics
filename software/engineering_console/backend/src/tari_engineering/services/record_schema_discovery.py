"""Read the firmware's record schema registry over an existing transport."""

from tari_engineering.models.record_schema import RecordSchemaRegistry
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError
from tari_engineering.transport.validation import validate_timeout


class RecordSchemaDiscoveryService:
    def __init__(self, transport: Transport, *, timeout_s: float = 3.0) -> None:
        validate_timeout(timeout_s)
        self._transport = transport
        self._timeout_s = timeout_s

    async def get_schemas(self) -> RecordSchemaRegistry:
        response = await self._transport.execute("GET_RECORD_SCHEMAS", timeout_s=self._timeout_s)
        if not response.terminal.ok:
            raise TransportCommandError(response)
        return parse_record_schema_registry(response.records)
