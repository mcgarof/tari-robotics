"""Parse schema discovery metadata without assuming a fixed firmware registry."""

from collections.abc import Sequence

from tari_engineering.models.record_schema import (
    EnumValue,
    RecordField,
    RecordSchema,
    RecordSchemaRegistry,
    WireType,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_values import parse_integer

SchemaKey = tuple[str, int]


def parse_record_schema_registry(records: Sequence[str]) -> RecordSchemaRegistry:
    """Build a registry atomically, resolving all references before publication."""
    headers: dict[SchemaKey, tuple[str, int]] = {}
    fields: dict[SchemaKey, dict[int, tuple[str, WireType, str]]] = {}
    enums: dict[tuple[SchemaKey, int], list[tuple[str, str]]] = {}

    try:
        for record in records:
            parts = record.split(",")
            if len(parts) < 4 or parts[1] != "1":
                raise ProtocolError("Invalid or unsupported schema metadata version")
            key = (parts[2], parse_integer(parts[3], 1, 0xFFFFFFFF))
            kind = parts[0]
            if kind == "SCHEMA" and len(parts) == 6:
                if key in headers:
                    raise ProtocolError("Duplicate SCHEMA header")
                headers[key] = (parts[4], parse_integer(parts[5], 1, 0xFFFFFFFF))
            elif kind == "FIELD" and len(parts) == 8:
                index = parse_integer(parts[4], 0, 0xFFFFFFFF)
                schema_fields = fields.setdefault(key, {})
                if index in schema_fields:
                    raise ProtocolError("Duplicate FIELD index")
                schema_fields[index] = (parts[5], WireType(parts[6]), parts[7])
            elif kind == "ENUM_VALUE" and len(parts) == 7:
                index = parse_integer(parts[4], 0, 0xFFFFFFFF)
                enums.setdefault((key, index), []).append((parts[5], parts[6]))
            else:
                raise ProtocolError(f"Invalid schema metadata record: {kind!r}")

        if fields.keys() - headers.keys():
            raise ProtocolError("FIELD without matching SCHEMA header")
        if any(index not in fields.get(key, {}) for key, index in enums):
            raise ProtocolError("ENUM_VALUE without matching FIELD")

        schemas = []
        for key, (name, count) in headers.items():
            schema_fields = fields.get(key, {})
            if len(schema_fields) != count:
                raise ProtocolError("SCHEMA field count mismatch")
            descriptors = []
            for index, (field_name, wire_type, unit) in sorted(schema_fields.items()):
                values = tuple(
                    EnumValue(value=parse_integer(value, *wire_type.bounds), name=symbol)
                    for value, symbol in enums.get((key, index), ())
                )
                descriptors.append(
                    RecordField(
                        index=index,
                        name=field_name,
                        wire_type=wire_type,
                        unit=unit,
                        enum_values=values,
                    )
                )
            schemas.append(
                RecordSchema(
                    record_type=key[0],
                    record_version=key[1],
                    name=name,
                    fields=tuple(descriptors),
                )
            )
        return RecordSchemaRegistry(format_version=1, schemas=tuple(schemas))
    except ProtocolError:
        raise
    except ValueError as exc:
        raise ProtocolError(f"Invalid record schema registry: {exc}") from exc
