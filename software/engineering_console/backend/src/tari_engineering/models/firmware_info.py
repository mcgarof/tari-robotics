"""Immutable firmware identification data."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

WireToken = Annotated[str, Field(pattern=r"^[\x21-\x2b\x2d-\x7e]+$")]
UInt32 = Annotated[int, Field(ge=0, le=0xFFFFFFFF)]


class FirmwareInfo(BaseModel):
    """Identity and debug protocol version advertised by the firmware."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    format_version: Literal[1]
    product: WireToken
    target: WireToken
    firmware_revision: WireToken
    protocol_major: UInt32
    protocol_minor: UInt32
