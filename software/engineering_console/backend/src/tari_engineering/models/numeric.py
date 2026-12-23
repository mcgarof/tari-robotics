"""Common numeric constraints for firmware-facing request models."""

from typing import Annotated

from pydantic import Field

FLOAT32_MAX = float.fromhex("0x1.fffffep+127")
Float32Number = Annotated[float, Field(allow_inf_nan=False, ge=-FLOAT32_MAX, le=FLOAT32_MAX)]
