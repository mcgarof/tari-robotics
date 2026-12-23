"""Flight sample discovery preserves signed values, units and reserved codes."""

import pytest

from tari_engineering.models.record_schema import WireType
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry

# Representative signed fields using the same wire metadata contract as F/S.
_METADATA = (
    "SCHEMA,1,F,1,FastFlightSample,3",
    "FIELD,1,F,1,0,timestamp_us,UINT32,us",
    "FIELD,1,F,1,1,pitch,INT16,mrad",
    "ENUM_VALUE,1,F,1,1,-32768,INVALID",
    "FIELD,1,F,1,2,left_wheel_speed,INT16,0.01rad/s",
    "ENUM_VALUE,1,F,1,2,-32768,INVALID",
)


def test_signed_flight_values_and_reserved_code() -> None:
    registry = parse_record_schema_registry(_METADATA)
    decoded = decode_record("F,1,4294967295,-32768,-32767", registry)
    assert decoded is not None
    timestamp, pitch, speed = decoded.fields
    assert timestamp.value == 4294967295
    assert pitch.wire_type == WireType.INT16
    assert (pitch.value, pitch.unit, pitch.symbolic_name) == (-32768, "mrad", "INVALID")
    assert (speed.value, speed.unit, speed.symbolic_name) == (-32767, "0.01rad/s", None)
    valid = decode_record("F,1,0,32767,0", registry)
    assert valid is not None
    assert valid.fields[1].value == 32767
    assert valid.fields[1].symbolic_name is None


@pytest.mark.parametrize("value", ["-32769", "32768", "1.5", "+1"])
def test_out_of_range_or_invalid_int16_is_rejected(value: str) -> None:
    registry = parse_record_schema_registry(_METADATA)
    with pytest.raises(ProtocolError):
        decode_record(f"F,1,0,{value},0", registry)


def test_int16_symbol_must_also_fit_the_wire_type() -> None:
    with pytest.raises(ProtocolError):
        parse_record_schema_registry([*_METADATA, "ENUM_VALUE,1,F,1,1,32768,OUT_OF_RANGE"])
