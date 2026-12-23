#include <unity.h>

#include <algorithm>
#include <cstdint>
#include <deque>
#include <string>

#include "control/ControlParameterRegistry.h"
#include "control/ControlParamsSerializer.h"
#include "observability/CommandDiscoveryPublisher.h"
#include "observability/ParameterDiscoveryPublisher.h"
#include "observability/RecordSchemaDiscoveryPublisher.h"
#include "observability/DebugSerialCoordinator.h"
#include "observability/LiveEventPublisher.h"
#include "observability/ObservabilityDump.h"
#include "observability/FirmwareInfoSerializer.h"
#include "observability/FlightRecorderStatus.h"
#include "observability/MotionTestStatusRecord.h"
#include "observability/RobotStatusRecord.h"
#include "observability/MotorStatusPublisher.h"
#include "observability/MotionTestCommandResult.h"

void setUp() {}
void tearDown() {}

namespace
{
// Independent wire fixtures. The live parameter values deliberately differ
// from boot defaults, so discovery cannot accidentally publish current values.
const std::string kFirmwareInfo =
    std::string("FW_INFO,1,TARI,NUCLEO_G474RE,") + firmware_info::kFirmwareVersion + ",1,0\n"
    "OK GET_FIRMWARE_INFO 1\n";

constexpr char kCommands[] =
    "CMD,1,DUMP_EVENTS,EVENTS,READ_ONLY,NONE\n"
    "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE\n"
    "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE\n"
    "CMD,1,CLEAR_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE\n"
    "CMD,1,REARM_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE\n"
    "CMD,1,SNAPSHOT_FAST,FLIGHT_RECORDER,STATE_CHANGING,NONE\n"
    "CMD,1,SNAPSHOT_SLOW,FLIGHT_RECORDER,STATE_CHANGING,NONE\n"
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE\n"
    "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS\n"
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE\n"
    "CMD,1,EVENTS_ON,EVENTS,STATE_CHANGING,NONE\n"
    "CMD,1,EVENTS_OFF,EVENTS,STATE_CHANGING,NONE\n"
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE\n"
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE\n"
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE\n"
    "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE\n"
    "CMD,1,GET_FLIGHT_STATUS,FLIGHT_RECORDER,READ_ONLY,NONE\n"
    "CMD,1,GET_MOTION_TEST_STATUS,DIAGNOSTICS,READ_ONLY,NONE\n"
    "CMD,1,START_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NAMED_PARAMETERS\n"
    "CMD,1,ABORT_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NONE\n"
    "CMD,1,GET_ROBOT_STATUS,DIAGNOSTICS,READ_ONLY,NONE\n"
    "CMD,1,GET_MOTOR_STATUS,DIAGNOSTICS,READ_ONLY,NONE\n"
    "OK GET_COMMANDS 22\n";

constexpr char kDescriptors[] =
    "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-\n"
    "PARAM_DESC,1,kdBalance,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-\n"
    "PARAM_DESC,1,kpSpeed,FLOAT32,Nm/(m/s),0,NONE,-,NONE,-\n"
    "PARAM_DESC,1,kiSpeed,FLOAT32,Nm/m,0,NONE,-,NONE,-\n"
    "PARAM_DESC,1,maxSpeedIntegralTorque,FLOAT32,Nm,0,INCLUSIVE,0,NONE,-\n"
    "PARAM_DESC,1,kpYaw,FLOAT32,Nm/rad,0,NONE,-,NONE,-\n"
    "PARAM_DESC,1,kdYaw,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-\n"
    "PARAM_DESC,1,wheelRadius,FLOAT32,m,0.0825499967,EXCLUSIVE,0,NONE,-\n"
    "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-\n"
    "OK GET_PARAM_DESCRIPTORS 9\n";

constexpr char kRecordSchemas[] =
    "SCHEMA,1,C,1,CanDriverStats,12\n"
    "FIELD,1,C,1,0,timestamp_us,UINT32,us\n"
    "FIELD,1,C,1,1,tx_queued_count,UINT32,count\n"
    "FIELD,1,C,1,2,tx_queue_full_count,UINT32,count\n"
    "FIELD,1,C,1,3,tx_invalid_frame_count,UINT32,count\n"
    "FIELD,1,C,1,4,tx_enqueue_error_count,UINT32,count\n"
    "FIELD,1,C,1,5,rx_frame_count,UINT32,count\n"
    "FIELD,1,C,1,6,rx_rejected_frame_count,UINT32,count\n"
    "FIELD,1,C,1,7,rx_read_error_count,UINT32,count\n"
    "FIELD,1,C,1,8,rx_fifo_full_events,UINT32,count\n"
    "FIELD,1,C,1,9,rx_fifo_lost_events,UINT32,count\n"
    "FIELD,1,C,1,10,rx_fifo_high_watermark,UINT32,count\n"
    "FIELD,1,C,1,11,last_rx_id,UINT32,-\n"
    "SCHEMA,1,P,1,CanControllerStatus,11\n"
    "FIELD,1,P,1,0,error_counters_valid,BOOL,-\n"
    "FIELD,1,P,1,1,protocol_status_valid,BOOL,-\n"
    "FIELD,1,P,1,2,tec,UINT8,count\n"
    "FIELD,1,P,1,3,rec,UINT8,count\n"
    "FIELD,1,P,1,4,cel,UINT8,count\n"
    "FIELD,1,P,1,5,lec,UINT8,-\n"
    "FIELD,1,P,1,6,activity,UINT8,-\n"
    "FIELD,1,P,1,7,rx_error_passive,BOOL,-\n"
    "FIELD,1,P,1,8,error_passive,BOOL,-\n"
    "FIELD,1,P,1,9,warning,BOOL,-\n"
    "FIELD,1,P,1,10,bus_off,BOOL,-\n"
    "SCHEMA,1,Q,1,CanRequestStats,7\n"
    "FIELD,1,Q,1,0,request_id,UINT8,-\n"
    "ENUM_VALUE,1,Q,1,0,0,LEFT_ENCODER\n"
    "ENUM_VALUE,1,Q,1,0,1,RIGHT_ENCODER\n"
    "ENUM_VALUE,1,Q,1,0,2,LEFT_IQ\n"
    "ENUM_VALUE,1,Q,1,0,3,RIGHT_IQ\n"
    "ENUM_VALUE,1,Q,1,0,4,BUS_VOLTAGE\n"
    "FIELD,1,Q,1,1,requests_queued,UINT32,count\n"
    "FIELD,1,Q,1,2,send_failures,UINT32,count\n"
    "FIELD,1,Q,1,3,retry_attempts,UINT32,count\n"
    "FIELD,1,Q,1,4,retry_successes,UINT32,count\n"
    "FIELD,1,Q,1,5,dropped_requests,UINT32,count\n"
    "FIELD,1,Q,1,6,skipped_slots,UINT32,count\n"
    "SCHEMA,1,F,1,FastFlightSample,9\n"
    "FIELD,1,F,1,0,timestamp_us,UINT32,us\n"
    "FIELD,1,F,1,1,pitch,INT16,mrad\n"
    "ENUM_VALUE,1,F,1,1,-32768,INVALID\n"
    "FIELD,1,F,1,2,pitch_rate,INT16,mrad/s\n"
    "ENUM_VALUE,1,F,1,2,-32768,INVALID\n"
    "FIELD,1,F,1,3,yaw,INT16,mrad\n"
    "ENUM_VALUE,1,F,1,3,-32768,INVALID\n"
    "FIELD,1,F,1,4,yaw_rate,INT16,mrad/s\n"
    "ENUM_VALUE,1,F,1,4,-32768,INVALID\n"
    "FIELD,1,F,1,5,left_wheel_speed,INT16,0.01rad/s\n"
    "ENUM_VALUE,1,F,1,5,-32768,INVALID\n"
    "FIELD,1,F,1,6,right_wheel_speed,INT16,0.01rad/s\n"
    "ENUM_VALUE,1,F,1,6,-32768,INVALID\n"
    "FIELD,1,F,1,7,left_torque,INT16,mNm\n"
    "ENUM_VALUE,1,F,1,7,-32768,INVALID\n"
    "FIELD,1,F,1,8,right_torque,INT16,mNm\n"
    "ENUM_VALUE,1,F,1,8,-32768,INVALID\n"
    "SCHEMA,1,S,1,SlowFlightSample,12\n"
    "FIELD,1,S,1,0,timestamp_us,UINT32,us\n"
    "FIELD,1,S,1,1,pitch,INT16,mrad\n"
    "ENUM_VALUE,1,S,1,1,-32768,INVALID\n"
    "FIELD,1,S,1,2,pitch_rate,INT16,mrad/s\n"
    "ENUM_VALUE,1,S,1,2,-32768,INVALID\n"
    "FIELD,1,S,1,3,yaw,INT16,mrad\n"
    "ENUM_VALUE,1,S,1,3,-32768,INVALID\n"
    "FIELD,1,S,1,4,yaw_rate,INT16,mrad/s\n"
    "ENUM_VALUE,1,S,1,4,-32768,INVALID\n"
    "FIELD,1,S,1,5,left_wheel_speed,INT16,0.01rad/s\n"
    "ENUM_VALUE,1,S,1,5,-32768,INVALID\n"
    "FIELD,1,S,1,6,right_wheel_speed,INT16,0.01rad/s\n"
    "ENUM_VALUE,1,S,1,6,-32768,INVALID\n"
    "FIELD,1,S,1,7,command_velocity,INT16,mm/s\n"
    "ENUM_VALUE,1,S,1,7,-32768,INVALID\n"
    "FIELD,1,S,1,8,command_steering,INT16,mrad/s\n"
    "ENUM_VALUE,1,S,1,8,-32768,INVALID\n"
    "FIELD,1,S,1,9,speed_integral_torque,INT16,mNm\n"
    "ENUM_VALUE,1,S,1,9,-32768,INVALID\n"
    "FIELD,1,S,1,10,robot_mode,UINT8,-\n"
    "FIELD,1,S,1,11,status_flags,UINT8,-\n"
    "SCHEMA,1,R,2,FlightRecorderStatus,14\n"
    "FIELD,1,R,2,0,fast_frozen,BOOL,-\n"
    "FIELD,1,R,2,1,fast_sample_count,UINT32,count\n"
    "FIELD,1,R,2,2,fast_capacity,UINT32,count\n"
    "FIELD,1,R,2,3,slow_frozen,BOOL,-\n"
    "FIELD,1,R,2,4,slow_sample_count,UINT32,count\n"
    "FIELD,1,R,2,5,slow_capacity,UINT32,count\n"
    "FIELD,1,R,2,6,capture_active,BOOL,-\n"
    "FIELD,1,R,2,7,capture_associated,BOOL,-\n"
    "FIELD,1,R,2,8,capture_test_state,UINT8,-\n"
    "ENUM_VALUE,1,R,2,8,0,IDLE\n"
    "ENUM_VALUE,1,R,2,8,1,RUNNING\n"
    "ENUM_VALUE,1,R,2,8,2,COMPLETED\n"
    "ENUM_VALUE,1,R,2,8,3,ABORTED\n"
    "FIELD,1,R,2,9,capture_abort_reason,UINT8,-\n"
    "ENUM_VALUE,1,R,2,9,0,NONE\n"
    "ENUM_VALUE,1,R,2,9,1,OPERATOR_REQUEST\n"
    "ENUM_VALUE,1,R,2,9,2,PERMISSION_LOST\n"
    "ENUM_VALUE,1,R,2,9,3,CLOCK_DISCONTINUITY\n"
    "FIELD,1,R,2,10,capture_elapsed_ms,UINT32,ms\n"
    "FIELD,1,R,2,11,capture_duration_ms,UINT32,ms\n"
    "FIELD,1,R,2,12,capture_excitation_started,BOOL,-\n"
    "FIELD,1,R,2,13,capture_excitation_started_at_us,UINT32,us\n"
    "SCHEMA,1,M,1,MotionTestStatus,7\n"
    "FIELD,1,M,1,0,selection,UINT8,-\n"
    "ENUM_VALUE,1,M,1,0,0,UNAVAILABLE\n"
    "ENUM_VALUE,1,M,1,0,1,NORMAL\n"
    "ENUM_VALUE,1,M,1,0,2,TEST\n"
    "FIELD,1,M,1,1,last_command_owner,UINT8,-\n"
    "ENUM_VALUE,1,M,1,1,0,NONE\n"
    "ENUM_VALUE,1,M,1,1,1,EXTERNAL_COMMAND\n"
    "ENUM_VALUE,1,M,1,1,2,LOCAL_TEST\n"
    "FIELD,1,M,1,2,state,UINT8,-\n"
    "ENUM_VALUE,1,M,1,2,0,IDLE\n"
    "ENUM_VALUE,1,M,1,2,1,RUNNING\n"
    "ENUM_VALUE,1,M,1,2,2,COMPLETED\n"
    "ENUM_VALUE,1,M,1,2,3,ABORTED\n"
    "FIELD,1,M,1,3,abort_reason,UINT8,-\n"
    "ENUM_VALUE,1,M,1,3,0,NONE\n"
    "ENUM_VALUE,1,M,1,3,1,OPERATOR_REQUEST\n"
    "ENUM_VALUE,1,M,1,3,2,PERMISSION_LOST\n"
    "ENUM_VALUE,1,M,1,3,3,CLOCK_DISCONTINUITY\n"
    "FIELD,1,M,1,4,elapsed_ms,UINT32,ms\n"
    "FIELD,1,M,1,5,duration_ms,UINT32,ms\n"
    "FIELD,1,M,1,6,max_duration_ms,UINT32,ms\n"
    "SCHEMA,1,E,1,Event,4\n"
    "FIELD,1,E,1,0,timestamp_us,UINT32,us\n"
    "FIELD,1,E,1,1,sequence,UINT32,-\n"
    "FIELD,1,E,1,2,event_id,UINT16,-\n"
    "ENUM_VALUE,1,E,1,2,0,CONTROL_OVERRUN\n"
    "ENUM_VALUE,1,E,1,2,1,IMU_FAULT\n"
    "ENUM_VALUE,1,E,1,2,2,TILT_EXCEEDED\n"
    "ENUM_VALUE,1,E,1,2,3,COMMAND_TIMEOUT\n"
    "ENUM_VALUE,1,E,1,2,4,MOTOR_HEARTBEAT_LOST\n"
    "ENUM_VALUE,1,E,1,2,5,MOTOR_FAULT\n"
    "ENUM_VALUE,1,E,1,2,6,SAFE_STOP_ENTERED\n"
    "ENUM_VALUE,1,E,1,2,7,FAULT_ENTERED\n"
    "ENUM_VALUE,1,E,1,2,8,PARAM_CHANGE\n"
    "ENUM_VALUE,1,E,1,2,9,ENABLE_ON\n"
    "ENUM_VALUE,1,E,1,2,10,ENABLE_OFF\n"
    "ENUM_VALUE,1,E,1,2,11,SAFETY_RESET_PRESSED\n"
    "ENUM_VALUE,1,E,1,2,12,MOTION_MODE_NORMAL\n"
    "ENUM_VALUE,1,E,1,2,13,MOTION_MODE_TEST\n"
    "FIELD,1,E,1,3,severity,UINT8,-\n"
    "ENUM_VALUE,1,E,1,3,0,INFO\n"
    "ENUM_VALUE,1,E,1,3,1,WARNING\n"
    "ENUM_VALUE,1,E,1,3,2,ERROR\n"
    "ENUM_VALUE,1,E,1,3,3,CRITICAL\n"
    "SCHEMA,1,B,1,RobotStatus,16\n"
    "FIELD,1,B,1,0,snapshot_timestamp_ms,UINT32,ms\n"
    "FIELD,1,B,1,1,control_cycle_valid,BOOL,-\n"
    "FIELD,1,B,1,2,control_cycle_age_ms,UINT32,ms\n"
    "FIELD,1,B,1,3,robot_mode,UINT8,-\n"
    "ENUM_VALUE,1,B,1,3,0,BOOT\n"
    "ENUM_VALUE,1,B,1,3,1,IDLE\n"
    "ENUM_VALUE,1,B,1,3,2,ACTIVE\n"
    "ENUM_VALUE,1,B,1,3,3,SAFE_STOP\n"
    "ENUM_VALUE,1,B,1,3,4,FAULT\n"
    "FIELD,1,B,1,4,enable_requested,BOOL,-\n"
    "FIELD,1,B,1,5,enable_release_required,BOOL,-\n"
    "FIELD,1,B,1,6,imu_health,UINT8,-\n"
    "ENUM_VALUE,1,B,1,6,0,OK\n"
    "ENUM_VALUE,1,B,1,6,1,UNAVAILABLE\n"
    "ENUM_VALUE,1,B,1,6,2,FAULT\n"
    "FIELD,1,B,1,7,motor_health,UINT8,-\n"
    "ENUM_VALUE,1,B,1,7,0,OK\n"
    "ENUM_VALUE,1,B,1,7,1,UNAVAILABLE\n"
    "ENUM_VALUE,1,B,1,7,2,FAULT\n"
    "FIELD,1,B,1,8,wheel_feedback_health,UINT8,-\n"
    "ENUM_VALUE,1,B,1,8,0,OK\n"
    "ENUM_VALUE,1,B,1,8,1,UNAVAILABLE\n"
    "ENUM_VALUE,1,B,1,8,2,FAULT\n"
    "FIELD,1,B,1,9,control_health,UINT8,-\n"
    "ENUM_VALUE,1,B,1,9,0,OK\n"
    "ENUM_VALUE,1,B,1,9,1,UNAVAILABLE\n"
    "ENUM_VALUE,1,B,1,9,2,FAULT\n"
    "FIELD,1,B,1,10,attitude_initialized,BOOL,-\n"
    "FIELD,1,B,1,11,tilt_exceeded,BOOL,-\n"
    "FIELD,1,B,1,12,invalid_torque_fault,BOOL,-\n"
    "FIELD,1,B,1,13,drive_enable_requested,BOOL,-\n"
    "FIELD,1,B,1,14,physical_motion_selection,UINT8,-\n"
    "ENUM_VALUE,1,B,1,14,0,UNAVAILABLE\n"
    "ENUM_VALUE,1,B,1,14,1,NORMAL\n"
    "ENUM_VALUE,1,B,1,14,2,TEST\n"
    "FIELD,1,B,1,15,command_fresh,BOOL,-\n"
    "SCHEMA,1,D,1,MotorDriveStatus,12\n"
    "FIELD,1,D,1,0,snapshot_timestamp_ms,UINT32,ms\n"
    "FIELD,1,D,1,1,apply_valid,BOOL,-\n"
    "FIELD,1,D,1,2,apply_age_ms,UINT32,ms\n"
    "FIELD,1,D,1,3,drive_enable_requested,BOOL,-\n"
    "FIELD,1,D,1,4,closed_loop_confirmed,BOOL,-\n"
    "FIELD,1,D,1,5,torque_clamped,BOOL,-\n"
    "FIELD,1,D,1,6,invalid_torque,BOOL,-\n"
    "FIELD,1,D,1,7,driver_torque_limit,INT32,mNm\n"
    "ENUM_VALUE,1,D,1,7,-2147483648,INVALID\n"
    "FIELD,1,D,1,8,bus_voltage_received,BOOL,-\n"
    "FIELD,1,D,1,9,bus_voltage_age_ms,UINT32,ms\n"
    "FIELD,1,D,1,10,bus_voltage_fresh,BOOL,-\n"
    "FIELD,1,D,1,11,bus_voltage,INT32,mV\n"
    "ENUM_VALUE,1,D,1,11,-2147483648,INVALID\n"
    "SCHEMA,1,A,1,MotorAxisStatus,23\n"
    "FIELD,1,A,1,0,snapshot_timestamp_ms,UINT32,ms\n"
    "FIELD,1,A,1,1,side,UINT8,-\n"
    "ENUM_VALUE,1,A,1,1,0,LEFT\n"
    "ENUM_VALUE,1,A,1,1,1,RIGHT\n"
    "FIELD,1,A,1,2,node_id,UINT8,-\n"
    "FIELD,1,A,1,3,axis_health,UINT8,-\n"
    "ENUM_VALUE,1,A,1,3,0,OK\n"
    "ENUM_VALUE,1,A,1,3,1,UNAVAILABLE\n"
    "ENUM_VALUE,1,A,1,3,2,FAULT\n"
    "FIELD,1,A,1,4,heartbeat_received,BOOL,-\n"
    "FIELD,1,A,1,5,heartbeat_age_ms,UINT32,ms\n"
    "FIELD,1,A,1,6,heartbeat_fresh,BOOL,-\n"
    "FIELD,1,A,1,7,axis_state,UINT8,-\n"
    "ENUM_VALUE,1,A,1,7,1,IDLE\n"
    "ENUM_VALUE,1,A,1,7,8,CLOSED_LOOP_CONTROL\n"
    "FIELD,1,A,1,8,axis_error,UINT32,-\n"
    "FIELD,1,A,1,9,last_requested_state,UINT8,-\n"
    "ENUM_VALUE,1,A,1,9,1,IDLE\n"
    "ENUM_VALUE,1,A,1,9,8,CLOSED_LOOP_CONTROL\n"
    "FIELD,1,A,1,10,state_request_tx,UINT8,-\n"
    "ENUM_VALUE,1,A,1,10,0,NOT_ATTEMPTED\n"
    "ENUM_VALUE,1,A,1,10,1,QUEUED\n"
    "ENUM_VALUE,1,A,1,10,2,ENQUEUE_FAILED\n"
    "FIELD,1,A,1,11,state_request_age_ms,UINT32,ms\n"
    "FIELD,1,A,1,12,last_requested_torque,INT32,mNm\n"
    "ENUM_VALUE,1,A,1,12,-2147483648,INVALID\n"
    "FIELD,1,A,1,13,torque_request_tx,UINT8,-\n"
    "ENUM_VALUE,1,A,1,13,0,NOT_ATTEMPTED\n"
    "ENUM_VALUE,1,A,1,13,1,QUEUED\n"
    "ENUM_VALUE,1,A,1,13,2,ENQUEUE_FAILED\n"
    "FIELD,1,A,1,14,torque_request_age_ms,UINT32,ms\n"
    "FIELD,1,A,1,15,encoder_received,BOOL,-\n"
    "FIELD,1,A,1,16,encoder_age_ms,UINT32,ms\n"
    "FIELD,1,A,1,17,encoder_fresh,BOOL,-\n"
    "FIELD,1,A,1,18,iq_received,BOOL,-\n"
    "FIELD,1,A,1,19,iq_age_ms,UINT32,ms\n"
    "FIELD,1,A,1,20,iq_fresh,BOOL,-\n"
    "FIELD,1,A,1,21,iq_setpoint,INT32,mA\n"
    "ENUM_VALUE,1,A,1,21,-2147483648,INVALID\n"
    "FIELD,1,A,1,22,iq_measured,INT32,mA\n"
    "ENUM_VALUE,1,A,1,22,-2147483648,INVALID\n"
    "OK GET_RECORD_SCHEMAS 240\n";

constexpr char kParams[] =
    "PARAMS kpBalance=1.000000 kdBalance=-2.000000 kpSpeed=3.000000 "
    "kiSpeed=-4.000000 maxSpeedIntegralTorque=5.000000 kpYaw=6.000000 "
    "kdYaw=-7.000000 wheelRadius=0.125000 maxTorque=9.000000\n"
    "OK GET_PARAMS 1\n";

struct FakeSerial
{
    std::deque<uint8_t> rx;
    std::string tx;
    std::size_t space = 16;
    std::size_t writeLimit = 3;

    int available() const { return static_cast<int>(rx.size()); }

    int read()
    {
        if (rx.empty()) return -1;
        const auto byte = rx.front();
        rx.pop_front();
        return byte;
    }

    void inject(const char* line)
    {
        while (*line)
            rx.push_back(static_cast<uint8_t>(*line++));
    }

    std::size_t availableForWrite() const { return space; }

    std::size_t write(const uint8_t* data, std::size_t length)
    {
        TEST_ASSERT_TRUE(length <= space);
        const auto count = std::min(length, writeLimit);
        tx.append(reinterpret_cast<const char*>(data), count);
        return count;
    }
};

// Native adapter for the discovery subset of main.cpp's dispatch and update
// wiring. It uses production protocol components, but does not execute main.cpp.
struct DiscoverySession
{
    FakeSerial serial;
    DebugSerialCoordinator coordinator;
    DebugTransaction transaction;
    ObservabilityDump dump;
    NonBlockingWriter writer;
    CommandDiscoveryPublisher commands;
    ParameterDiscoveryPublisher descriptors;
    RecordSchemaDiscoveryPublisher schemas;
    FlightRecorder<FastFlightSample, 3> fast;
    FlightRecorder<SlowFlightSample, 2> slow;
    MotionCommandArbiter arbiter{{1.0f, 2.0f}, 200, 500};
    MotionCommandOwner lastOwner = MotionCommandOwner::NONE;
    MotionTestStartHandoff handoff{10};
    MotionTestFlightCapture capture;
    struct CountingBus : CanBus
    {
        unsigned sends = 0;
        unsigned reads = 0;
        bool send(const CanFrame&) override { ++sends; return true; }
        bool receive(CanFrame&) override { ++reads; return false; }
    } bus;
    OdescMotorController driver{bus, {0, OdescAxisDirection::Inverted},
        {1, OdescAxisDirection::Normal}, 200};
    MotorStatusPublisher motors;
    std::size_t motorCapacity = 256;
    RobotStatusSnapshot lastRobotCycle;
    bool robotActive = false;
    uint32_t lastReceivedAtMs = 0;
    EventRecorder<4> events;
    LiveEventPublisher<4> live;

    char buffer[256]{};
    std::size_t descriptorCapacity = sizeof(buffer);
    std::size_t schemaCapacity = sizeof(buffer);
    unsigned dispatches = 0;
    uint32_t nowMs = 0;
    ControlParams current{1.0f, -2.0f, 3.0f, -4.0f, 5.0f, 6.0f, -7.0f, 0.125f, 9.0f};

    void dispatch(const ParsedDebugCommand& parsed)
    {
        ++dispatches;
        lastReceivedAtMs = parsed.receivedAtMs;
        TEST_ASSERT_TRUE(transaction.start(parsed.commandId));
        TEST_ASSERT_FALSE(dump.active());
        TEST_ASSERT_FALSE(writer.busy());

        if (parsed.status != DebugParseStatus::OK)
        {
            TEST_ASSERT_TRUE(parsed.status == DebugParseStatus::INVALID_ARGUMENTS);
            transaction.finish(DebugError::INVALID_ARGUMENTS, 0);
            return;
        }

        switch (parsed.type)
        {
        case DebugCommand::GET_COMMANDS:
            TEST_ASSERT_TRUE(commands.start(writer));
            TEST_ASSERT_TRUE(dump.start(ObservabilityDumpState::COMMANDS));
            return;
        case DebugCommand::GET_PARAM_DESCRIPTORS:
            TEST_ASSERT_TRUE(descriptors.start(writer));
            TEST_ASSERT_TRUE(dump.start(ObservabilityDumpState::PARAM_DESCRIPTORS));
            return;
        case DebugCommand::GET_RECORD_SCHEMAS:
            TEST_ASSERT_TRUE(schemas.start(writer));
            TEST_ASSERT_TRUE(dump.start(ObservabilityDumpState::RECORD_SCHEMAS));
            return;
        case DebugCommand::GET_FLIGHT_STATUS:
        {
            const auto status = captureFlightRecorderStatus(fast, slow, capture);
            const auto length = serializeFlightRecorderStatus(status, buffer, sizeof(buffer));
            TEST_ASSERT_TRUE(length != 0);
            TEST_ASSERT_TRUE(writer.begin(buffer, length));
            transaction.dataStarted();
            return;
        }
        case DebugCommand::START_MOTION_TEST:
        {
            const auto result = handoff.submit(parsed.motionStep,
                parsed.receivedAtMs, arbiter, robotActive, parsed.captureFlight);
            if (result != MotionTestRequestResult::QUEUED)
                transaction.finish(motionTestStartError(result), 0);
            return;
        }
        case DebugCommand::ABORT_MOTION_TEST:
            arbiter.abortTest(nowMs);
            capture.finishIfTerminal(arbiter.testStatus(), fast, slow);
            transaction.finish(DebugError::NONE, 0);
            return;
        case DebugCommand::GET_MOTOR_STATUS:
            TEST_ASSERT_TRUE(motors.start(writer, nowMs, driver, lastRobotCycle, 30));
            TEST_ASSERT_TRUE(dump.start(ObservabilityDumpState::MOTOR_STATUS));
            return;
        case DebugCommand::GET_ROBOT_STATUS:
        {
            const auto length = serializeRobotStatus(lastRobotCycle, nowMs, buffer, sizeof(buffer));
            TEST_ASSERT_TRUE(length != 0);
            TEST_ASSERT_TRUE(writer.begin(buffer, length));
            transaction.dataStarted();
            return;
        }
        case DebugCommand::GET_MOTION_TEST_STATUS:
        {
            const auto status = captureMotionTestStatus(arbiter, lastOwner);
            const auto length = serializeMotionTestStatus(status, buffer, sizeof(buffer));
            TEST_ASSERT_TRUE(length != 0);
            TEST_ASSERT_TRUE(writer.begin(buffer, length));
            transaction.dataStarted();
            return;
        }
        case DebugCommand::GET_FIRMWARE_INFO:
        {
            const auto length = serializeFirmwareInfo(buffer, sizeof(buffer));
            TEST_ASSERT_TRUE(length != 0);
            TEST_ASSERT_TRUE(writer.begin(buffer, length));
            transaction.dataStarted();
            return;
        }
        case DebugCommand::GET_PARAMS:
        {
            const auto length = serializeControlParams(current, buffer, sizeof(buffer));
            TEST_ASSERT_TRUE(length != 0);
            TEST_ASSERT_TRUE(writer.begin(buffer, length));
            transaction.dataStarted();
            return;
        }
        default:
            TEST_ASSERT_TRUE(false);
        }
    }

    void updateTransaction()
    {
        switch (dump.state())
        {
        case ObservabilityDumpState::MOTOR_STATUS:
            motors.update(serial, writer, buffer, motorCapacity);
            if (!motors.active())
            {
                dump.stop();
                transaction.finishDump(motors.result(), motors.publishedRecordCount());
            }
            break;
        case ObservabilityDumpState::COMMANDS:
            commands.update(serial, writer, buffer, sizeof(buffer));
            if (!commands.active())
            {
                dump.stop();
                transaction.finishDump(commands.result(), commands.publishedRecordCount());
            }
            break;
        case ObservabilityDumpState::PARAM_DESCRIPTORS:
            descriptors.update(serial, writer, buffer, descriptorCapacity);
            if (!descriptors.active())
            {
                dump.stop();
                transaction.finishDump(descriptors.result(), descriptors.publishedRecordCount());
            }
            break;
        case ObservabilityDumpState::RECORD_SCHEMAS:
            schemas.update(serial, writer, buffer, schemaCapacity);
            if (!schemas.active())
            {
                dump.stop();
                transaction.finishDump(schemas.result(), schemas.publishedRecordCount());
            }
            break;
        case ObservabilityDumpState::IDLE:
            break;
        default:
            TEST_ASSERT_TRUE(false);
        }
        if (!dump.active())
            transaction.update(serial, writer, buffer, sizeof(buffer));
    }

    void tick()
    {
        coordinator.update(serial, nowMs++, transaction, live.busy(),
            [&](const ParsedDebugCommand& parsed) { dispatch(parsed); },
            [&]() { updateTransaction(); },
            [&](bool allow) { live.update(events, serial, allow); });
        TEST_ASSERT_TRUE(static_cast<unsigned>(commands.active()) +
            static_cast<unsigned>(descriptors.active()) +
            static_cast<unsigned>(schemas.active()) +
            static_cast<unsigned>(motors.active()) <= 1);
        TEST_ASSERT_TRUE(transaction.state() != DebugTransaction::State::FAILED);
    }

    void controlTick()
    {
        const bool captureRequested = handoff.pendingCaptureRequested();
        const auto result = handoff.consume(arbiter, nowMs, robotActive);
        capture.onStartResult(result, captureRequested, fast, slow);
        if (result != MotionTestRequestResult::NO_REQUEST)
            transaction.finish(motionTestStartError(result), 0);
        lastOwner = arbiter.update(nowMs, nowMs * 1000u, robotActive).owner;
        capture.finishIfTerminal(arbiter.testStatus(), fast, slow);
    }

    void waitForDispatch(unsigned target)
    {
        for (unsigned i = 0; i < 2048 && dispatches < target; ++i)
            tick();
        TEST_ASSERT_EQUAL_UINT(target, dispatches);
    }

    void finish()
    {
        // Allow one tick per byte of the longest reply plus record handoffs.
        constexpr auto maxTicks = sizeof(kRecordSchemas) + kRecordSchemaDiscoveryCount;
        for (std::size_t i = 0; i < maxTicks && transaction.active(); ++i)
            tick();
        TEST_ASSERT_FALSE(transaction.active());
        TEST_ASSERT_FALSE(dump.active());
        TEST_ASSERT_FALSE(commands.active());
        TEST_ASSERT_FALSE(descriptors.active());
        TEST_ASSERT_FALSE(schemas.active());
        TEST_ASSERT_FALSE(motors.active());
        TEST_ASSERT_FALSE(writer.busy());
    }

    void request(const char* line)
    {
        TEST_ASSERT_FALSE(transaction.active());
        const auto target = dispatches + 1;
        serial.inject(line);
        waitForDispatch(target);
        finish();
    }
};
}

void test_discovery_session_reuses_transport_and_buffer()
{
    DiscoverySession session;
    const std::string expected = kFirmwareInfo + kCommands + kDescriptors + kRecordSchemas + kParams;

    for (unsigned round = 1; round <= 2; ++round)
    {
        const auto offset = session.serial.tx.size();
        session.request("GET_FIRMWARE_INFO\n");
        session.request("GET_COMMANDS\n");
        session.request("GET_PARAM_DESCRIPTORS\r\n");
        session.request("GET_RECORD_SCHEMAS\n");
        session.request("GET_PARAMS\n");
        TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.substr(offset).c_str());
        TEST_ASSERT_EQUAL_UINT(round * 5, session.dispatches);
        TEST_ASSERT_EQUAL_UINT(0, session.coordinator.stats().transactionViolationCount);
    }
}

void test_cross_command_pipelining_under_backpressure()
{
    DiscoverySession session;
    session.serial.space = 0;
    session.serial.inject("GET_COMMANDS\n");
    session.waitForDispatch(1);
    TEST_ASSERT_TRUE(session.commands.active());
    TEST_ASSERT_TRUE(session.writer.busy());

    // A different request during a stalled transfer must not start a second
    // publisher or corrupt the pending data in the shared buffer.
    session.serial.inject("GET_PARAM_DESCRIPTORS\n");
    session.tick();
    TEST_ASSERT_EQUAL_UINT(1, session.dispatches);
    TEST_ASSERT_EQUAL_UINT(1, session.coordinator.stats().transactionViolationCount);
    TEST_ASSERT_TRUE(session.serial.tx.empty());
    TEST_ASSERT_FALSE(session.descriptors.active());

    session.serial.space = 16;
    session.finish();
    TEST_ASSERT_EQUAL_STRING(kCommands, session.serial.tx.c_str());
    session.request("GET_PARAM_DESCRIPTORS\n");
    session.request("GET_PARAMS\n");
    const std::string expected = std::string(kCommands) + kDescriptors + kParams;
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
}

void test_live_records_do_not_interleave_discovery_transaction()
{
    DiscoverySession session;
    session.live.enable();
    session.events.record(100, EventId::CONTROL_OVERRUN, EventSeverity::WARNING);
    session.tick();
    TEST_ASSERT_TRUE(session.live.busy());
    session.serial.inject("GET_PARAM_DESCRIPTORS\n");
    session.tick();
    TEST_ASSERT_EQUAL_UINT(0, session.dispatches);

    session.waitForDispatch(1);
    TEST_ASSERT_FALSE(session.live.busy());
    session.events.record(200, EventId::IMU_FAULT, EventSeverity::ERROR);
    session.finish();

    const std::string expected = std::string("EVENT E,1,100,0,0,1\n") + kDescriptors;
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
    TEST_ASSERT_EQUAL_UINT(1, session.live.nextSequence());

    for (unsigned i = 0; i < 100 && session.live.nextSequence() < 2; ++i)
        session.tick();

    TEST_ASSERT_EQUAL_UINT(2, session.live.nextSequence());
    TEST_ASSERT_EQUAL_STRING((expected + "EVENT E,1,200,1,1,2\n").c_str(),
        session.serial.tx.c_str());
    session.request("GET_PARAMS\n");
    TEST_ASSERT_EQUAL_STRING((expected + "EVENT E,1,200,1,1,2\n" + kParams).c_str(),
        session.serial.tx.c_str());
}

void test_descriptor_failure_and_invalid_arguments_allow_next_command()
{
    DiscoverySession session;
    session.descriptorCapacity = 1; // Inject serializer failure only for descriptor data.
    session.request("GET_PARAM_DESCRIPTORS\n");
    TEST_ASSERT_TRUE(session.descriptors.result() == PublishResult::FAILED);
    TEST_ASSERT_EQUAL_STRING("ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR 0\n",
        session.serial.tx.c_str());

    session.descriptorCapacity = sizeof(session.buffer);
    session.request("GET_PARAM_DESCRIPTORS extra\n");
    session.request("GET_PARAMS\n");
    session.request("GET_PARAM_DESCRIPTORS\n");
    const std::string expected =
        std::string("ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR 0\n"
                    "ERROR GET_PARAM_DESCRIPTORS INVALID_ARGUMENTS 0\n") +
        kParams + kDescriptors;
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
    TEST_ASSERT_EQUAL_UINT(4, session.dispatches);
}

void test_firmware_info_stall_and_invalid_arguments()
{
    DiscoverySession session;
    session.serial.space = 0;
    session.serial.inject("GET_FIRMWARE_INFO\n");
    session.waitForDispatch(1);
    TEST_ASSERT_TRUE(session.writer.busy());
    TEST_ASSERT_TRUE(session.transaction.state() == DebugTransaction::State::DATA);
    session.tick();
    TEST_ASSERT_TRUE(session.serial.tx.empty());

    session.serial.space = 16;
    session.finish();
    TEST_ASSERT_EQUAL_STRING(kFirmwareInfo.c_str(), session.serial.tx.c_str());

    session.request("GET_FIRMWARE_INFO extra\n");
    session.request("GET_PARAMS\n");
    const std::string expected = kFirmwareInfo +
        "ERROR GET_FIRMWARE_INFO INVALID_ARGUMENTS 0\n" + kParams;
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
    TEST_ASSERT_EQUAL_UINT(3, session.dispatches);
}

void test_record_schema_backpressure_then_recovery()
{
    DiscoverySession session;
    session.serial.space = 0;
    session.serial.inject("GET_RECORD_SCHEMAS\n");
    session.waitForDispatch(1);
    for (unsigned i = 0; i < 10; ++i) session.tick();
    TEST_ASSERT_TRUE(session.schemas.active());
    TEST_ASSERT_EQUAL_UINT(0, session.schemas.publishedRecordCount());
    TEST_ASSERT_TRUE(session.serial.tx.empty());

    session.serial.space = 16;
    session.finish();
    TEST_ASSERT_EQUAL_UINT(240, session.schemas.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING(kRecordSchemas, session.serial.tx.c_str());

    session.request("GET_RECORD_SCHEMAS extra\n");
    session.request("GET_PARAMS\n");
    const std::string expected = std::string(kRecordSchemas) +
        "ERROR GET_RECORD_SCHEMAS INVALID_ARGUMENTS 0\n" + kParams;
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
}

void test_record_schema_partial_failure_then_restart()
{
    DiscoverySession session;
    session.serial.inject("GET_RECORD_SCHEMAS\n");
    session.waitForDispatch(1);
    for (unsigned i = 0; i < 100 && session.schemas.publishedRecordCount() == 0; ++i)
        session.tick();
    TEST_ASSERT_EQUAL_UINT(1, session.schemas.publishedRecordCount());
    session.schemaCapacity = 1;
    session.finish();
    TEST_ASSERT_TRUE(session.schemas.result() == PublishResult::FAILED);
    TEST_ASSERT_EQUAL_STRING("SCHEMA,1,C,1,CanDriverStats,12\n"
        "ERROR GET_RECORD_SCHEMAS INTERNAL_ERROR 1\n", session.serial.tx.c_str());
    session.schemaCapacity = sizeof(session.buffer);
    session.request("GET_RECORD_SCHEMAS\n");
    TEST_ASSERT_EQUAL_UINT(240, session.schemas.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING((std::string("SCHEMA,1,C,1,CanDriverStats,12\n"
        "ERROR GET_RECORD_SCHEMAS INTERNAL_ERROR 1\n") + kRecordSchemas).c_str(),
        session.serial.tx.c_str());
}

void test_record_schema_registry_bounds()
{
    char buffer[256]{};
    TEST_ASSERT_EQUAL_UINT(240, kRecordSchemaDiscoveryCount);
    constexpr auto last = kRecordSchemaDiscoveryCount - 1;
    const auto length = serializeRecordSchemaDiscoveryAt(last, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ENUM_VALUE,1,A,1,22,-2147483648,INVALID\n", buffer);
    TEST_ASSERT_EQUAL_UINT(length, serializeRecordSchemaDiscoveryAt(last, buffer, length + 1));
    TEST_ASSERT_EQUAL_UINT(0, serializeRecordSchemaDiscoveryAt(last, buffer, length));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeRecordSchemaDiscoveryAt(kRecordSchemaDiscoveryCount, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeRecordSchemaDiscoveryAt(0, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeRecordSchemaDiscoveryAt(0, buffer, 0));
}

void test_recorder_status_transaction_and_invalid_arguments()
{
    DiscoverySession session;
    session.fast.record(1, FastFlightSample{});
    session.fast.freeze();
    session.slow.record(2, SlowFlightSample{});
    session.slow.record(3, SlowFlightSample{});

    session.serial.space = 0;
    session.serial.inject("GET_FLIGHT_STATUS\n");
    session.waitForDispatch(1);
    for (unsigned i = 0; i < 10; ++i) session.tick();
    TEST_ASSERT_TRUE(session.transaction.active());
    TEST_ASSERT_TRUE(session.serial.tx.empty());

    // Snapshot is serialized at dispatch, not sampled again during writes.
    session.slow.clear();
    session.serial.space = 16;
    session.finish();
    TEST_ASSERT_EQUAL_STRING("R,2,1,1,3,0,2,2,0,0,0,0,0,0,0,0\nOK GET_FLIGHT_STATUS 1\n",
        session.serial.tx.c_str());
    TEST_ASSERT_TRUE(session.fast.frozen());
    TEST_ASSERT_EQUAL_UINT(1, session.fast.size());
    TEST_ASSERT_FALSE(session.slow.frozen());

    session.serial.tx.clear();
    session.request("GET_FLIGHT_STATUS extra\n");
    session.request("GET_FLIGHT_STATUS\n");
    TEST_ASSERT_EQUAL_STRING("ERROR GET_FLIGHT_STATUS INVALID_ARGUMENTS 0\n"
        "R,2,1,1,3,0,0,2,0,0,0,0,0,0,0,0\nOK GET_FLIGHT_STATUS 1\n",
        session.serial.tx.c_str());
}

void test_motor_status_freezes_both_axes_before_blocked_tx()
{
    DiscoverySession session;
    session.serial.space = 0;
    session.serial.inject("GET_MOTOR_STATUS\n");
    session.waitForDispatch(1);
    const auto at = std::to_string(session.nowMs);
    TEST_ASSERT_TRUE(session.motors.active());
    TEST_ASSERT_EQUAL_UINT(0, session.bus.sends);
    TEST_ASSERT_EQUAL_UINT(0, session.bus.reads);

    // Advance the actual driver before either A record has been serialized.
    session.driver.update(100);
    session.driver.apply({true, 1.0f, 2.0f});
    session.lastRobotCycle.valid = true;
    session.lastRobotCycle.driveEnableRequested = true;
    TEST_ASSERT_FALSE(session.motors.start(session.writer, 100,
        session.driver, session.lastRobotCycle, 30));
    session.serial.space = 1;
    session.finish();
    const auto expected = "D,1," + at + ",0,0,0,0,0,0,5000,0,0,0,0\n" +
        "A,1," + at + ",0,0,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0\n" +
        "A,1," + at + ",1,1,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0\n" +
        "OK GET_MOTOR_STATUS 3\n";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
    TEST_ASSERT_EQUAL_UINT(4, session.bus.sends);
    TEST_ASSERT_EQUAL_UINT(1, session.bus.reads);
}

void test_motor_status_partial_failure_recovery_and_invalid_arguments()
{
    DiscoverySession session;
    session.request("GET_MOTOR_STATUS extra\n");
    TEST_ASSERT_EQUAL_STRING("ERROR GET_MOTOR_STATUS INVALID_ARGUMENTS 0\n",
        session.serial.tx.c_str());
    session.serial.tx.clear();
    session.serial.inject("GET_MOTOR_STATUS\n");
    session.waitForDispatch(2);
    for (unsigned i = 0; i < 128 && !session.motors.publishedRecordCount(); ++i)
        session.tick();
    TEST_ASSERT_EQUAL_UINT(1, session.motors.publishedRecordCount());
    session.motorCapacity = 1;
    session.finish();
    TEST_ASSERT_TRUE(session.serial.tx.find("ERROR GET_MOTOR_STATUS INTERNAL_ERROR 1\n")
        != std::string::npos);
    session.motorCapacity = sizeof(session.buffer);
    session.request("GET_MOTOR_STATUS\n");
    TEST_ASSERT_EQUAL_UINT(3, session.motors.publishedRecordCount());
    TEST_ASSERT_TRUE(session.serial.tx.find("OK GET_MOTOR_STATUS 3\n") != std::string::npos);
    TEST_ASSERT_EQUAL_UINT(0, session.bus.sends);
    TEST_ASSERT_EQUAL_UINT(0, session.bus.reads);
}

void test_robot_status_uses_dispatch_snapshot_and_rejects_arguments()
{
    DiscoverySession session;
    session.serial.space = 0;
    session.serial.inject("GET_ROBOT_STATUS\n");
    session.waitForDispatch(1);
    const auto capturedAt = session.nowMs;
    session.lastRobotCycle.valid = true;
    session.lastRobotCycle.completedAtMs = capturedAt;
    session.serial.space = 16;
    session.finish();
    const auto expected = "B,1," + std::to_string(capturedAt) +
        ",0,0,0,0,0,1,1,1,1,0,0,0,0,0,0\nOK GET_ROBOT_STATUS 1\n";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());

    session.serial.tx.clear();
    session.request("GET_ROBOT_STATUS extra\n");
    TEST_ASSERT_EQUAL_STRING("ERROR GET_ROBOT_STATUS INVALID_ARGUMENTS 0\n",
        session.serial.tx.c_str());
}

void test_motion_status_transaction_and_snapshot()
{
    DiscoverySession session;
    session.arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    session.serial.space = 0;
    session.serial.inject("GET_MOTION_TEST_STATUS\n");
    session.waitForDispatch(1);
    TEST_ASSERT_TRUE(session.transaction.active());
    session.arbiter.setSelection(MotionSourceSelection::TEST, 1);

    session.serial.space = 16;
    session.finish();
    TEST_ASSERT_EQUAL_STRING("M,1,1,0,0,0,0,0,500\nOK GET_MOTION_TEST_STATUS 1\n",
        session.serial.tx.c_str());

    session.serial.tx.clear();
    session.request("GET_MOTION_TEST_STATUS extra\n");
    session.request("GET_MOTION_TEST_STATUS\n");
    TEST_ASSERT_EQUAL_STRING("ERROR GET_MOTION_TEST_STATUS INVALID_ARGUMENTS 0\n"
        "M,1,2,0,0,0,0,0,500\nOK GET_MOTION_TEST_STATUS 1\n",
        session.serial.tx.c_str());
}

void test_motion_commands_acknowledge_only_after_admission()
{
    DiscoverySession session;
    session.arbiter.setSelection(MotionSourceSelection::TEST, 0);
    session.robotActive = true;
    session.nowMs = 100;
    constexpr char line[] = "START_MOTION_TEST profile=STEP velocity=0.1 steering=0 "
        "baseline_ms=10 excitation_ms=100 recovery_ms=20\n";

    session.serial.inject(line);
    session.waitForDispatch(1);
    TEST_ASSERT_TRUE(session.lastReceivedAtMs >= 100);
    TEST_ASSERT_TRUE(session.lastReceivedAtMs < session.nowMs);
    TEST_ASSERT_TRUE(session.transaction.state() == DebugTransaction::State::EXECUTING);
    TEST_ASSERT_TRUE(session.serial.tx.empty());
    TEST_ASSERT_TRUE(session.arbiter.testStatus().state == MotionTestState::IDLE);
    session.controlTick();
    TEST_ASSERT_TRUE(session.arbiter.testStatus().state == MotionTestState::RUNNING);
    session.finish();
    TEST_ASSERT_EQUAL_STRING("OK START_MOTION_TEST 0\n", session.serial.tx.c_str());

    session.serial.tx.clear();
    session.request("ABORT_MOTION_TEST\n");
    session.controlTick();
    TEST_ASSERT_TRUE(session.arbiter.testStatus().state == MotionTestState::ABORTED);
    TEST_ASSERT_TRUE(session.lastOwner == MotionCommandOwner::NONE);
    session.request("ABORT_MOTION_TEST\n");
    TEST_ASSERT_EQUAL_STRING("OK ABORT_MOTION_TEST 0\nOK ABORT_MOTION_TEST 0\n",
        session.serial.tx.c_str());

    session.serial.tx.clear();
    session.serial.inject(line);
    session.waitForDispatch(4);
    session.nowMs = session.lastReceivedAtMs + 11;
    session.controlTick();
    session.finish();
    TEST_ASSERT_EQUAL_STRING("ERROR START_MOTION_TEST INVALID_STATE 0\n",
        session.serial.tx.c_str());
    TEST_ASSERT_TRUE(session.arbiter.testStatus().state == MotionTestState::ABORTED);
}

void test_capture_status_survives_later_unrelated_test()
{
    DiscoverySession session;
    session.arbiter.setSelection(MotionSourceSelection::TEST, 0);
    session.robotActive = true;
    session.nowMs = 100;
    session.serial.inject("START_MOTION_TEST profile=STEP velocity=0.1 steering=0 "
        "baseline_ms=0 excitation_ms=100 recovery_ms=20 capture=1\n");
    session.waitForDispatch(1);
    const auto startMs = session.nowMs;
    session.controlTick();
    session.finish();
    TEST_ASSERT_TRUE(session.capture.active());
    session.serial.tx.clear();
    session.request("GET_FLIGHT_STATUS\n");
    TEST_ASSERT_EQUAL_STRING("R,2,0,0,3,0,0,2,1,0,0,0,0,0,0,0\nOK GET_FLIGHT_STATUS 1\n",
        session.serial.tx.c_str());

    session.fast.record(startMs * 1000u, FastFlightSample{});
    session.slow.record(startMs * 1000u, SlowFlightSample{});
    session.nowMs = startMs + 120;
    session.controlTick();
    session.serial.tx.clear();
    session.request("GET_FLIGHT_STATUS\n");
    const auto expected = std::string("R,2,1,1,3,1,1,2,0,1,2,0,120,120,1,") +
        std::to_string(startMs * 1000u) + "\nOK GET_FLIGHT_STATUS 1\n";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());

    session.serial.tx.clear();
    session.serial.inject("START_MOTION_TEST profile=STEP velocity=0.1 steering=0 "
        "baseline_ms=0 excitation_ms=100 recovery_ms=20\n");
    session.waitForDispatch(4);
    session.controlTick();
    session.finish();
    TEST_ASSERT_TRUE(session.arbiter.testStatus().state == MotionTestState::RUNNING);
    session.serial.tx.clear();
    session.request("GET_FLIGHT_STATUS\n");
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), session.serial.tx.c_str());
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_discovery_session_reuses_transport_and_buffer);
    RUN_TEST(test_cross_command_pipelining_under_backpressure);
    RUN_TEST(test_live_records_do_not_interleave_discovery_transaction);
    RUN_TEST(test_descriptor_failure_and_invalid_arguments_allow_next_command);
    RUN_TEST(test_firmware_info_stall_and_invalid_arguments);
    RUN_TEST(test_record_schema_backpressure_then_recovery);
    RUN_TEST(test_record_schema_partial_failure_then_restart);
    RUN_TEST(test_record_schema_registry_bounds);
    RUN_TEST(test_recorder_status_transaction_and_invalid_arguments);
    RUN_TEST(test_motor_status_freezes_both_axes_before_blocked_tx);
    RUN_TEST(test_motor_status_partial_failure_recovery_and_invalid_arguments);
    RUN_TEST(test_robot_status_uses_dispatch_snapshot_and_rejects_arguments);
    RUN_TEST(test_motion_status_transaction_and_snapshot);
    RUN_TEST(test_motion_commands_acknowledge_only_after_admission);
    RUN_TEST(test_capture_status_survives_later_unrelated_test);
    return UNITY_END();
}
