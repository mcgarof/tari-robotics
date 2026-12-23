"""Read-only replay fixture for a hardware-independent API demonstration."""

from tari_engineering.transport.flight_demo import (
    FLIGHT_DEMO_COMMANDS,
    flight_demo_dumps,
    flight_demo_metadata,
)
from tari_engineering.transport.replay import ReplayTransport

_COMMANDS = (
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE",
    *FLIGHT_DEMO_COMMANDS,
)


# Replay fixture matching the firmware schema-1 contract.
_RECORD_SCHEMAS = (
    "SCHEMA,1,C,1,CanDriverStats,12",
    "FIELD,1,C,1,0,timestamp_us,UINT32,us",
    "FIELD,1,C,1,1,tx_queued_count,UINT32,count",
    "FIELD,1,C,1,2,tx_queue_full_count,UINT32,count",
    "FIELD,1,C,1,3,tx_invalid_frame_count,UINT32,count",
    "FIELD,1,C,1,4,tx_enqueue_error_count,UINT32,count",
    "FIELD,1,C,1,5,rx_frame_count,UINT32,count",
    "FIELD,1,C,1,6,rx_rejected_frame_count,UINT32,count",
    "FIELD,1,C,1,7,rx_read_error_count,UINT32,count",
    "FIELD,1,C,1,8,rx_fifo_full_events,UINT32,count",
    "FIELD,1,C,1,9,rx_fifo_lost_events,UINT32,count",
    "FIELD,1,C,1,10,rx_fifo_high_watermark,UINT32,count",
    "FIELD,1,C,1,11,last_rx_id,UINT32,-",
    "SCHEMA,1,P,1,CanControllerStatus,11",
    "FIELD,1,P,1,0,error_counters_valid,BOOL,-",
    "FIELD,1,P,1,1,protocol_status_valid,BOOL,-",
    "FIELD,1,P,1,2,tec,UINT8,count",
    "FIELD,1,P,1,3,rec,UINT8,count",
    "FIELD,1,P,1,4,cel,UINT8,count",
    "FIELD,1,P,1,5,lec,UINT8,-",
    "FIELD,1,P,1,6,activity,UINT8,-",
    "FIELD,1,P,1,7,rx_error_passive,BOOL,-",
    "FIELD,1,P,1,8,error_passive,BOOL,-",
    "FIELD,1,P,1,9,warning,BOOL,-",
    "FIELD,1,P,1,10,bus_off,BOOL,-",
    "SCHEMA,1,Q,1,CanRequestStats,7",
    "FIELD,1,Q,1,0,request_id,UINT8,-",
    "ENUM_VALUE,1,Q,1,0,0,LEFT_ENCODER",
    "ENUM_VALUE,1,Q,1,0,1,RIGHT_ENCODER",
    "ENUM_VALUE,1,Q,1,0,2,LEFT_IQ",
    "ENUM_VALUE,1,Q,1,0,3,RIGHT_IQ",
    "ENUM_VALUE,1,Q,1,0,4,BUS_VOLTAGE",
    "FIELD,1,Q,1,1,requests_queued,UINT32,count",
    "FIELD,1,Q,1,2,send_failures,UINT32,count",
    "FIELD,1,Q,1,3,retry_attempts,UINT32,count",
    "FIELD,1,Q,1,4,retry_successes,UINT32,count",
    "FIELD,1,Q,1,5,dropped_requests,UINT32,count",
    "FIELD,1,Q,1,6,skipped_slots,UINT32,count",
)


def demo_responses() -> dict[str, list[str]]:
    """Return independent, read-only replay fixtures."""
    schemas = (*_RECORD_SCHEMAS, *flight_demo_metadata())
    return {
        **flight_demo_dumps(),
        "GET_FIRMWARE_INFO": [
            "FW_INFO,1,TARI,NUCLEO_G474RE,demo,1,0",
            "OK GET_FIRMWARE_INFO 1",
        ],
        "GET_COMMANDS": [*_COMMANDS, f"OK GET_COMMANDS {len(_COMMANDS)}"],
        "GET_RECORD_SCHEMAS": [
            *schemas,
            f"OK GET_RECORD_SCHEMAS {len(schemas)}",
        ],
        "GET_PARAM_DESCRIPTORS": [
            "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
            "OK GET_PARAM_DESCRIPTORS 1",
        ],
        "GET_PARAMS": ["PARAMS maxTorque=5.000000", "OK GET_PARAMS 1"],
        "GET_CAN_STATS": [
            "C,1,100,1,0,0,0,1,0,0,0,0,0,0",
            "P,1,1,1,0,0,0,0,0,0,0,0,0",
            *(f"Q,1,{index},1,0,0,0,0,0" for index in range(5)),
            "OK GET_CAN_STATS 7",
        ],
    }


def create_demo_transport() -> ReplayTransport:
    """Return a fresh simulated connection with no write capability."""
    return ReplayTransport(demo_responses())
