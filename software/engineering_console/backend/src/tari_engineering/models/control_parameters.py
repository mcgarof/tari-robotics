"""Immutable control parameter metadata and observed runtime values."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tari_engineering.models.numeric import FLOAT32_MAX as FLOAT32_MAX
from tari_engineering.models.numeric import Float32Number

# Names must be usable as unescaped NAME=VALUE tokens in the debug protocol.
ParameterName = Annotated[str, Field(pattern=r"^[\x21-\x2b\x2d-\x3c\x3e-\x7e]+$")]
UnitToken = Annotated[str, Field(pattern=r"^[\x21-\x2b\x2d-\x7e]+$")]


class ParameterType(StrEnum):
    FLOAT32 = "FLOAT32"


class BoundKind(StrEnum):
    NONE = "NONE"
    INCLUSIVE = "INCLUSIVE"
    EXCLUSIVE = "EXCLUSIVE"


class ParameterBound(BaseModel):
    """One validation bound; an unbounded side has no numeric value."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    kind: BoundKind
    value: Float32Number | None

    @model_validator(mode="after")
    def validate_bound(self) -> "ParameterBound":
        if (self.kind == BoundKind.NONE) != (self.value is None):
            raise ValueError("NONE requires no value; other bounds require a finite value")
        return self


class ParameterDescriptor(BaseModel):
    """Static firmware metadata, not recommended or safe tuning ranges."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: ParameterName
    value_type: ParameterType
    unit: UnitToken
    boot_default: Float32Number
    minimum: ParameterBound
    maximum: ParameterBound

    @model_validator(mode="after")
    def validate_default(self) -> "ParameterDescriptor":
        # A valid default also witnesses a non-empty interval.
        lower = self.minimum.value
        upper = self.maximum.value
        default = self.boot_default
        if lower is not None and (
            default < lower or (default == lower and self.minimum.kind == BoundKind.EXCLUSIVE)
        ):
            raise ValueError("Boot default violates minimum")
        if upper is not None and (
            default > upper or (default == upper and self.maximum.kind == BoundKind.EXCLUSIVE)
        ):
            raise ValueError("Boot default violates maximum")
        return self


class ParameterRegistry(BaseModel):
    """Complete static metadata advertised by GET_PARAM_DESCRIPTORS."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    format_version: Literal[1]
    descriptors: tuple[ParameterDescriptor, ...] = Field(min_length=1)

    def find(self, name: str) -> ParameterDescriptor | None:
        return next((item for item in self.descriptors if item.name == name), None)

    @model_validator(mode="after")
    def validate_names(self) -> "ParameterRegistry":
        if len({item.name for item in self.descriptors}) != len(self.descriptors):
            raise ValueError("Duplicate parameter descriptor name")
        return self


class ParameterValue(BaseModel):
    """One observed parameter value, rounded by the firmware for GET_PARAMS."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: ParameterName
    value: Float32Number


class ParameterValues(BaseModel):
    """Current values from a single GET_PARAMS response."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    values: tuple[ParameterValue, ...] = Field(min_length=1)

    def find(self, name: str) -> ParameterValue | None:
        return next((item for item in self.values if item.name == name), None)

    @model_validator(mode="after")
    def validate_names(self) -> "ParameterValues":
        if len({item.name for item in self.values}) != len(self.values):
            raise ValueError("Duplicate parameter value name")
        return self


class ParameterSnapshot(BaseModel):
    """Validated pairing of metadata and one observed set of values."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    registry: ParameterRegistry
    current: ParameterValues

    @model_validator(mode="after")
    def validate_names(self) -> "ParameterSnapshot":
        expected = {item.name for item in self.registry.descriptors}
        actual = {item.name for item in self.current.values}
        if expected != actual:
            raise ValueError(
                f"Parameter names do not match: missing={sorted(expected - actual)}, "
                f"unexpected={sorted(actual - expected)}"
            )
        # Do not validate rounded GET_PARAMS values against descriptor bounds.
        return self


class ParameterUpdate(BaseModel):
    """One requested assignment, distinct from an observed runtime value."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: ParameterName
    value: Float32Number


class ParameterUpdateRequest(BaseModel):
    """A nonempty subset of unique requested parameter assignments."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    updates: tuple[ParameterUpdate, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_names(self) -> "ParameterUpdateRequest":
        if len({item.name for item in self.updates}) != len(self.updates):
            raise ValueError("Duplicate requested parameter name")
        return self
