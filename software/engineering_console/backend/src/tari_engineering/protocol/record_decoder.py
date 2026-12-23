"""Decode known records via the firmware's schema; leave unknown records intact."""

from tari_engineering.models.record_schema import (
    DecodedField,
    DecodedRecord,
    RecordSchemaRegistry,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_values import parse_integer, parse_wire_value


def decode_record(record: str, registry: RecordSchemaRegistry) -> DecodedRecord | None:
    """Return None for unknown types/versions; reject malformed known payloads."""
    parts = record.split(",")
    record_type = parts[0]
    if not any(schema.record_type == record_type for schema in registry.schemas):
        return None
    if len(parts) < 2:
        raise ProtocolError("Missing record version")
    version = parse_integer(parts[1], 1, 0xFFFFFFFF)
    schema = registry.find(record_type, version)
    if schema is None:
        return None
    if len(parts) != len(schema.fields) + 2:
        raise ProtocolError(f"Field count mismatch for {record_type!r} version {version}")

    decoded = []
    for field, token in zip(schema.fields, parts[2:], strict=True):
        value = parse_wire_value(token, field.wire_type)
        symbol = next((entry.name for entry in field.enum_values if entry.value == value), None)
        decoded.append(
            DecodedField(
                name=field.name,
                wire_type=field.wire_type,
                unit=field.unit,
                value=value,
                symbolic_name=symbol,
            )
        )
    return DecodedRecord(
        record_type=record_type,
        record_version=version,
        schema_name=schema.name,
        fields=tuple(decoded),
        raw=record,
    )
