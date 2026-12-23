"""The generic decoder interprets the discovered motion status record."""

from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry

# Independent wire fixture for M version 1.
_METADATA = (
    "SCHEMA,1,M,1,MotionTestStatus,7",
    "FIELD,1,M,1,0,selection,UINT8,-",
    "ENUM_VALUE,1,M,1,0,0,UNAVAILABLE",
    "ENUM_VALUE,1,M,1,0,1,NORMAL",
    "ENUM_VALUE,1,M,1,0,2,TEST",
    "FIELD,1,M,1,1,last_command_owner,UINT8,-",
    "ENUM_VALUE,1,M,1,1,0,NONE",
    "ENUM_VALUE,1,M,1,1,1,EXTERNAL_COMMAND",
    "ENUM_VALUE,1,M,1,1,2,LOCAL_TEST",
    "FIELD,1,M,1,2,state,UINT8,-",
    "ENUM_VALUE,1,M,1,2,0,IDLE",
    "ENUM_VALUE,1,M,1,2,1,RUNNING",
    "ENUM_VALUE,1,M,1,2,2,COMPLETED",
    "ENUM_VALUE,1,M,1,2,3,ABORTED",
    "FIELD,1,M,1,3,abort_reason,UINT8,-",
    "ENUM_VALUE,1,M,1,3,0,NONE",
    "ENUM_VALUE,1,M,1,3,1,OPERATOR_REQUEST",
    "ENUM_VALUE,1,M,1,3,2,PERMISSION_LOST",
    "ENUM_VALUE,1,M,1,3,3,CLOCK_DISCONTINUITY",
    "FIELD,1,M,1,4,elapsed_ms,UINT32,ms",
    "FIELD,1,M,1,5,duration_ms,UINT32,ms",
    "FIELD,1,M,1,6,max_duration_ms,UINT32,ms",
)


def test_motion_status_symbolic_values_are_discovered() -> None:
    registry = parse_record_schema_registry(_METADATA)
    raw = "M,1,2,0,3,2,25,150,500"
    decoded = decode_record(raw, registry)
    assert decoded is not None
    assert decoded.schema_name == "MotionTestStatus"
    assert decoded.raw == raw
    assert [field.symbolic_name for field in decoded.fields[:4]] == [
        "TEST",
        "NONE",
        "ABORTED",
        "PERMISSION_LOST",
    ]
    assert [field.value for field in decoded.fields[4:]] == [25, 150, 500]
    assert all(field.unit == "ms" for field in decoded.fields[4:])


def test_disabled_motion_status_preserves_zero_max_duration() -> None:
    registry = parse_record_schema_registry(_METADATA)
    decoded = decode_record("M,1,1,0,0,0,0,0,0", registry)
    assert decoded is not None
    assert decoded.fields[0].symbolic_name == "NORMAL"
    assert decoded.fields[2].symbolic_name == "IDLE"
    assert decoded.fields[-1].value == 0
