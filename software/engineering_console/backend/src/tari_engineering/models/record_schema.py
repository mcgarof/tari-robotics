"""Immutable descriptors for firmware-advertised record layouts."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SchemaToken = Annotated[str, Field(pattern=r"^[\x20-\x2b\x2d-\x7e]+$")]
RecordVersion = Annotated[int, Field(gt=0, le=0xFFFFFFFF)]
FieldIndex = Annotated[int, Field(ge=0, le=0xFFFFFFFF)]


class WireType(StrEnum):
    UINT8 = "UINT8"
    UINT16 = "UINT16"
    UINT32 = "UINT32"
    INT16 = "INT16"
    INT32 = "INT32"
    BOOL = "BOOL"

    @property
    def bounds(self) -> tuple[int, int]:
        return {
            WireType.UINT8: (0, 0xFF),
            WireType.UINT16: (0, 0xFFFF),
            WireType.UINT32: (0, 0xFFFFFFFF),
            WireType.INT16: (-0x8000, 0x7FFF),
            WireType.INT32: (-0x80000000, 0x7FFFFFFF),
            WireType.BOOL: (0, 1),
        }[self]


class SchemaModel(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class EnumValue(SchemaModel):
    value: int
    name: SchemaToken


class RecordField(SchemaModel):
    index: FieldIndex
    name: SchemaToken
    wire_type: WireType
    unit: SchemaToken
    enum_values: tuple[EnumValue, ...] = ()

    @model_validator(mode="after")
    def validate_enum_values(self) -> "RecordField":
        if self.wire_type == WireType.BOOL and self.enum_values:
            raise ValueError("Boolean fields cannot have enum mappings")
        low, high = self.wire_type.bounds
        if any(not low <= entry.value <= high for entry in self.enum_values):
            raise ValueError("Enum value outside wire type range")
        if len({entry.value for entry in self.enum_values}) != len(self.enum_values):
            raise ValueError("Duplicate enum value")
        if len({entry.name for entry in self.enum_values}) != len(self.enum_values):
            raise ValueError("Duplicate enum name")
        return self


class RecordSchema(SchemaModel):
    record_type: SchemaToken
    record_version: RecordVersion
    name: SchemaToken
    fields: tuple[RecordField, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_fields(self) -> "RecordSchema":
        if any(field.index != index for index, field in enumerate(self.fields)):
            raise ValueError("Field indices must be consecutive and ordered")
        if len({field.name for field in self.fields}) != len(self.fields):
            raise ValueError("Duplicate field name")
        return self


class RecordSchemaRegistry(SchemaModel):
    format_version: Literal[1]
    schemas: tuple[RecordSchema, ...] = Field(min_length=1)

    def find(self, record_type: str, record_version: int) -> RecordSchema | None:
        return next(
            (
                schema
                for schema in self.schemas
                if (schema.record_type, schema.record_version) == (record_type, record_version)
            ),
            None,
        )

    @model_validator(mode="after")
    def validate_keys(self) -> "RecordSchemaRegistry":
        keys = {(schema.record_type, schema.record_version) for schema in self.schemas}
        if len(keys) != len(self.schemas):
            raise ValueError("Duplicate record schema key")
        return self


class DecodedField(SchemaModel):
    name: SchemaToken
    wire_type: WireType
    unit: SchemaToken
    value: int | bool
    symbolic_name: SchemaToken | None = None


class DecodedRecord(SchemaModel):
    record_type: SchemaToken
    record_version: RecordVersion
    schema_name: SchemaToken
    fields: tuple[DecodedField, ...]
    raw: str
