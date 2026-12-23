// Generated from FastAPI OpenAPI. Do not edit manually.

export interface paths {
    "/api/v1/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Session */
        get: operations["get_session_api_v1_session_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/commands/execute": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Execute Command
         * @description Execute one permitted argument-free command for the observed session.
         */
        post: operations["execute_command_api_v1_session_commands_execute_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/connect": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Connect */
        post: operations["connect_api_v1_session_connect_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/disconnect": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Disconnect */
        post: operations["disconnect_api_v1_session_disconnect_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/flight-recorder/read": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Read Flight Recorder
         * @description Read one frozen recorder and return a complete historical time series.
         */
        post: operations["read_flight_recorder_api_v1_session_flight_recorder_read_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/flight-recorder/rearm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Rearm Flight Recorder
         * @description Explicitly discard both buffer contents and verify recording state.
         */
        post: operations["rearm_flight_recorder_api_v1_session_flight_recorder_rearm_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/flight-recorder/snapshot": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Snapshot Flight Recorder
         * @description Freeze the selected recorder once, then observe both buffer states.
         */
        post: operations["snapshot_flight_recorder_api_v1_session_flight_recorder_snapshot_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/flight-recorder/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Get Flight Recorder Status
         * @description Read both buffer states without reserving or changing either buffer.
         */
        post: operations["get_flight_recorder_status_api_v1_session_flight_recorder_status_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/motion-test/abort": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Abort Motion Test
         * @description Request one abort without assuming status decoding or a previous start ACK.
         */
        post: operations["abort_motion_test_api_v1_session_motion_test_abort_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/motion-test/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Start Motion Test
         * @description Admit one explicit start after fresh preflight; never retry it.
         */
        post: operations["start_motion_test_api_v1_session_motion_test_start_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/motion-test/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Motion Test Status
         * @description Observe experiment status for the specified session; never start or abort.
         */
        get: operations["get_motion_test_status_api_v1_session_motion_test_status_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/parameters/apply": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Apply Parameters
         * @description Submit one batch and reconcile with firmware read-back; never retry a write.
         */
        post: operations["apply_parameters_api_v1_session_parameters_apply_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/parameters/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Retry Parameters
         * @description Retry parameter discovery/read-back for the observed session; never write.
         */
        post: operations["retry_parameters_api_v1_session_parameters_retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session/record-schemas/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Retry Record Schemas */
        post: operations["retry_record_schemas_api_v1_session_record_schemas_retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Health
         * @description Report HTTP process liveness, not physical robot health.
         */
        get: operations["health_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * BoundKind
         * @enum {string}
         */
        BoundKind: "NONE" | "INCLUSIVE" | "EXCLUSIVE";
        /**
         * Capability
         * @enum {string}
         */
        Capability: "CAN_DIAGNOSTICS" | "FLIGHT_RECORDER" | "LIVE_EVENTS" | "PARAMETER_READING" | "PARAMETER_TUNING" | "RECORD_DECODING";
        /**
         * CapabilityState
         * @description Application readiness, not authorization or robot operating mode.
         */
        CapabilityState: {
            capability: components["schemas"]["Capability"];
            issue?: components["schemas"]["SessionIssue"] | null;
            /** @default UNKNOWN */
            status?: components["schemas"]["CapabilityStatus"];
        };
        /**
         * CapabilityStatus
         * @enum {string}
         */
        CapabilityStatus: "UNKNOWN" | "INITIALIZING" | "AVAILABLE" | "UNAVAILABLE" | "UNSUPPORTED";
        /**
         * CommandAccess
         * @enum {string}
         */
        CommandAccess: "READ_ONLY" | "STATE_CHANGING" | "DESTRUCTIVE";
        /**
         * CommandArguments
         * @enum {string}
         */
        CommandArguments: "NONE" | "NAMED_PARAMETERS";
        /**
         * CommandCategory
         * @enum {string}
         */
        CommandCategory: "SYSTEM" | "PARAMETERS" | "DIAGNOSTICS" | "EVENTS" | "FLIGHT_RECORDER";
        /**
         * CommandDescriptor
         * @description Static command metadata, not runtime availability or authorization.
         */
        CommandDescriptor: {
            access: components["schemas"]["CommandAccess"];
            arguments: components["schemas"]["CommandArguments"];
            category: components["schemas"]["CommandCategory"];
            /** Name */
            name: string;
        };
        /**
         * CommandExecutionRequest
         * @description An exact command name and the generation observed by the caller.
         */
        CommandExecutionRequest: {
            /** Command */
            command: string;
            /** Session Id */
            session_id: number;
        };
        /**
         * CommandExecutionResponse
         * @description A completed wire transaction, including valid firmware ERRORs.
         */
        CommandExecutionResponse: {
            /** Command Id */
            command_id: string;
            /** Error Reason */
            error_reason: string | null;
            /** Ok */
            ok: boolean;
            /** Record Count */
            record_count: number;
            /** Record Interpretations */
            record_interpretations: components["schemas"]["RecordInterpretation"][];
            /** Records */
            records: string[];
            /** Session Id */
            session_id: number;
        };
        /**
         * CommandRegistry
         * @description A complete, validated command discovery snapshot.
         */
        CommandRegistry: {
            /** Commands */
            commands: components["schemas"]["CommandDescriptor"][];
            /**
             * Format Version
             * @constant
             */
            format_version: 1;
        };
        /** DecodedField */
        DecodedField: {
            /** Name */
            name: string;
            /** Symbolic Name */
            symbolic_name?: string | null;
            /** Unit */
            unit: string;
            /** Value */
            value: number | boolean;
            wire_type: components["schemas"]["WireType"];
        };
        /** DecodedRecord */
        DecodedRecord: {
            /** Fields */
            fields: components["schemas"]["DecodedField"][];
            /** Raw */
            raw: string;
            /** Record Type */
            record_type: string;
            /** Record Version */
            record_version: number;
            /** Schema Name */
            schema_name: string;
        };
        /** EnumValue */
        EnumValue: {
            /** Name */
            name: string;
            /** Value */
            value: number;
        };
        /**
         * FirmwareInfo
         * @description Identity and debug protocol version advertised by the firmware.
         */
        FirmwareInfo: {
            /** Firmware Revision */
            firmware_revision: string;
            /**
             * Format Version
             * @constant
             */
            format_version: 1;
            /** Product */
            product: string;
            /** Protocol Major */
            protocol_major: number;
            /** Protocol Minor */
            protocol_minor: number;
            /** Target */
            target: string;
        };
        /**
         * FlightBufferStatus
         * @description State and occupancy of one buffer at command dispatch.
         */
        FlightBufferStatus: {
            /** Capacity */
            capacity: number;
            /** Frozen */
            frozen: boolean;
            /** Sample Count */
            sample_count: number;
        };
        /**
         * FlightChannel
         * @description A named numeric channel with both encoded and display units.
         */
        FlightChannel: {
            /** Name */
            name: string;
            /** Source Unit */
            source_unit: string;
            /** Unit */
            unit: string;
            /** Values */
            values: (number | null)[];
            wire_type: components["schemas"]["WireType"];
        };
        /**
         * FlightMotionCaptureStatus
         * @description Observed capture context. A missing timestamp means no excitation was emitted.
         */
        FlightMotionCaptureStatus: {
            abort_reason: components["schemas"]["MotionTestAbortReason"];
            /** Active */
            active: boolean;
            /** Associated */
            associated: boolean;
            /** Duration Ms */
            duration_ms: number;
            /** Elapsed Ms */
            elapsed_ms: number;
            /** Excitation Started At Us */
            excitation_started_at_us: number | null;
            test_state: components["schemas"]["MotionTestState"];
        };
        /**
         * FlightRecorder
         * @enum {string}
         */
        FlightRecorder: "FAST" | "SLOW";
        /**
         * FlightRecorderAction
         * @enum {string}
         */
        FlightRecorderAction: "SNAPSHOT_FAST" | "SNAPSHOT_SLOW" | "REARM_FLIGHT";
        /**
         * FlightRecorderActionOutcome
         * @enum {string}
         */
        FlightRecorderActionOutcome: "VERIFIED" | "STATE_MISMATCH" | "READBACK_FAILED" | "DEVICE_ERROR" | "COMMAND_UNCERTAIN";
        /**
         * FlightRecorderActionResponse
         * @description A lifecycle result associated with the requesting session generation.
         */
        FlightRecorderActionResponse: {
            result: components["schemas"]["FlightRecorderActionResult"];
            /** Session Id */
            session_id: number;
        };
        /**
         * FlightRecorderActionResult
         * @description Completed workflow outcome; only a valid readback carries observed status.
         */
        FlightRecorderActionResult: {
            action: components["schemas"]["FlightRecorderAction"];
            /** Message */
            message?: string | null;
            outcome: components["schemas"]["FlightRecorderActionOutcome"];
            status?: components["schemas"]["FlightRecorderStatus"] | null;
        };
        /**
         * FlightRecorderReadRequest
         * @description Select a recorder in the caller's observed session, without free-form commands.
         */
        FlightRecorderReadRequest: {
            recorder: components["schemas"]["FlightRecorder"];
            /** Session Id */
            session_id: number;
        };
        /**
         * FlightRecorderReadResponse
         * @description A completed historical acquisition, with raw data and a plot-ready projection.
         */
        FlightRecorderReadResponse: {
            motion_capture?: components["schemas"]["FlightMotionCaptureStatus"] | null;
            /** Raw Records */
            raw_records: string[];
            recorder: components["schemas"]["FlightRecorder"];
            /** Sample Count */
            sample_count: number;
            /** Session Id */
            session_id: number;
            time_series: components["schemas"]["FlightTimeSeries"];
        };
        /**
         * FlightRecorderRearmRequest
         * @description Explicit authorization to discard both live buffer contents.
         */
        FlightRecorderRearmRequest: {
            /**
             * Confirm Discard
             * @constant
             */
            confirm_discard: true;
            /** Session Id */
            session_id: number;
        };
        /**
         * FlightRecorderSnapshotRequest
         * @description Select exactly one buffer to freeze, without discarding its records.
         */
        FlightRecorderSnapshotRequest: {
            recorder: components["schemas"]["FlightRecorder"];
            /** Session Id */
            session_id: number;
        };
        /**
         * FlightRecorderStatus
         * @description One observation containing both buffer states.
         */
        FlightRecorderStatus: {
            capture?: components["schemas"]["FlightMotionCaptureStatus"] | null;
            fast: components["schemas"]["FlightBufferStatus"];
            slow: components["schemas"]["FlightBufferStatus"];
        };
        /**
         * FlightRecorderStatusRequest
         * @description Read a fresh status for the caller's observed session.
         */
        FlightRecorderStatusRequest: {
            /** Session Id */
            session_id: number;
        };
        /**
         * FlightRecorderStatusResponse
         * @description A completed status observation, fenced by session generation.
         */
        FlightRecorderStatusResponse: {
            /** Session Id */
            session_id: number;
            status: components["schemas"]["FlightRecorderStatus"];
        };
        /**
         * FlightTimeSeries
         * @description One recorder timeline, relative to the first recorded timestamp.
         */
        FlightTimeSeries: {
            /** Channels */
            channels: components["schemas"]["FlightChannel"][];
            /** Elapsed Us */
            elapsed_us: number[];
            /** Origin Timestamp Us */
            origin_timestamp_us: number | null;
            /** Record Type */
            record_type: string | null;
            /** Record Version */
            record_version: number | null;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * MotionCommandOwner
         * @enum {string}
         */
        MotionCommandOwner: "NONE" | "EXTERNAL_COMMAND" | "LOCAL_TEST";
        /**
         * MotionSourceSelection
         * @enum {string}
         */
        MotionSourceSelection: "UNAVAILABLE" | "NORMAL" | "TEST";
        /**
         * MotionStepRequest
         * @description Complete Step request, not an authorized or accepted motion profile.
         */
        MotionStepRequest: {
            /** Baseline Ms */
            baseline_ms: number;
            /** Excitation Ms */
            excitation_ms: number;
            /**
             * Profile
             * @constant
             */
            profile: "STEP";
            /** Recovery Ms */
            recovery_ms: number;
            /** Steering */
            steering: number;
            /** Velocity */
            velocity: number;
        };
        /**
         * MotionTestAbortReason
         * @enum {string}
         */
        MotionTestAbortReason: "NONE" | "OPERATOR_REQUEST" | "PERMISSION_LOST" | "CLOCK_DISCONTINUITY";
        /**
         * MotionTestAbortRequest
         * @description Request abort for the caller's observed connection.
         */
        MotionTestAbortRequest: {
            /** Session Id */
            session_id: number;
        };
        /**
         * MotionTestAction
         * @enum {string}
         */
        MotionTestAction: "START_MOTION_TEST" | "ABORT_MOTION_TEST";
        /**
         * MotionTestActionOutcome
         * @enum {string}
         */
        MotionTestActionOutcome: "ACKNOWLEDGED" | "REJECTED" | "COMMAND_UNCERTAIN";
        /**
         * MotionTestActionResponse
         * @description A completed command outcome, not an observed experiment state.
         */
        MotionTestActionResponse: {
            result: components["schemas"]["MotionTestActionResult"];
            /** Session Id */
            session_id: number;
        };
        /**
         * MotionTestActionResult
         * @description Terminal response outcome, deliberately not an observed experiment status.
         */
        MotionTestActionResult: {
            action: components["schemas"]["MotionTestAction"];
            /** Error Reason */
            error_reason?: string | null;
            /** Message */
            message?: string | null;
            outcome: components["schemas"]["MotionTestActionOutcome"];
        };
        /**
         * MotionTestErrorDetail
         * @description Machine-readable distinction between admission and communication failures.
         */
        MotionTestErrorDetail: {
            kind: components["schemas"]["MotionTestErrorKind"];
            /** Message */
            message: string;
        };
        /**
         * MotionTestErrorKind
         * @enum {string}
         */
        MotionTestErrorKind: "SESSION_CONFLICT" | "NOT_ADMITTED" | "STATUS_UNAVAILABLE" | "COMMAND_OUTCOME_UNKNOWN";
        /**
         * MotionTestErrorResponse
         * @description HTTPException detail envelope for motion test operation errors.
         */
        MotionTestErrorResponse: {
            detail: components["schemas"]["MotionTestErrorDetail"];
        };
        /**
         * MotionTestStartRequest
         * @description Explicit complete profile for the caller's observed connection.
         */
        MotionTestStartRequest: {
            /**
             * Capture
             * @default false
             */
            capture?: boolean;
            config: components["schemas"]["MotionStepRequest"];
            /**
             * Confirm Discard
             * @default false
             */
            confirm_discard?: boolean;
            /** Session Id */
            session_id: number;
        };
        /**
         * MotionTestState
         * @enum {string}
         */
        MotionTestState: "IDLE" | "RUNNING" | "COMPLETED" | "ABORTED";
        /**
         * MotionTestStatus
         * @description One observed status; last_command_owner refers to the previous control cycle.
         */
        MotionTestStatus: {
            abort_reason: components["schemas"]["MotionTestAbortReason"];
            /** Duration Ms */
            duration_ms: number;
            /** Elapsed Ms */
            elapsed_ms: number;
            last_command_owner: components["schemas"]["MotionCommandOwner"];
            /** Max Duration Ms */
            max_duration_ms: number;
            selection: components["schemas"]["MotionSourceSelection"];
            state: components["schemas"]["MotionTestState"];
        };
        /**
         * MotionTestStatusResponse
         * @description A fresh observation associated with one session generation.
         */
        MotionTestStatusResponse: {
            /** Session Id */
            session_id: number;
            status: components["schemas"]["MotionTestStatus"];
        };
        /**
         * ParameterBound
         * @description One validation bound; an unbounded side has no numeric value.
         */
        ParameterBound: {
            kind: components["schemas"]["BoundKind"];
            /** Value */
            value: number | null;
        };
        /**
         * ParameterDescriptor
         * @description Static firmware metadata, not recommended or safe tuning ranges.
         */
        ParameterDescriptor: {
            /** Boot Default */
            boot_default: number;
            maximum: components["schemas"]["ParameterBound"];
            minimum: components["schemas"]["ParameterBound"];
            /** Name */
            name: string;
            /** Unit */
            unit: string;
            value_type: components["schemas"]["ParameterType"];
        };
        /**
         * ParameterFreshness
         * @description Validity of the last observed parameter values, not connection health.
         * @enum {string}
         */
        ParameterFreshness: "UNKNOWN" | "VALID" | "UPDATING" | "STALE";
        /**
         * ParameterRegistry
         * @description Complete static metadata advertised by GET_PARAM_DESCRIPTORS.
         */
        ParameterRegistry: {
            /** Descriptors */
            descriptors: components["schemas"]["ParameterDescriptor"][];
            /**
             * Format Version
             * @constant
             */
            format_version: 1;
        };
        /**
         * ParameterRetryRequest
         * @description Reacquire parameter metadata or values without writing.
         */
        ParameterRetryRequest: {
            /** Session Id */
            session_id: number;
        };
        /**
         * ParameterTuningOutcome
         * @enum {string}
         */
        ParameterTuningOutcome: "READBACK_COMPLETE" | "WRITE_REJECTED" | "WRITE_UNCERTAIN" | "READBACK_FAILED";
        /**
         * ParameterTuningRequest
         * @description JSON array of assignments for the caller's observed connection.
         */
        ParameterTuningRequest: {
            /** Session Id */
            session_id: number;
            /** Updates */
            updates: components["schemas"]["ParameterUpdate"][];
        };
        /**
         * ParameterTuningResponse
         * @description Completed application outcome and authoritative session projection.
         */
        ParameterTuningResponse: {
            /** Message */
            message?: string | null;
            outcome: components["schemas"]["ParameterTuningOutcome"];
            readback_failure_kind?: components["schemas"]["ReadbackFailureKind"] | null;
            session: components["schemas"]["SessionResponse"];
            /** Write Error Reason */
            write_error_reason: string | null;
            /** Write Ok */
            write_ok: boolean;
            /** Write Record Count */
            write_record_count: number;
            /** Write Records */
            write_records: string[];
        };
        /**
         * ParameterType
         * @enum {string}
         */
        ParameterType: "FLOAT32";
        /**
         * ParameterUpdate
         * @description One requested assignment, distinct from an observed runtime value.
         */
        ParameterUpdate: {
            /** Name */
            name: string;
            /** Value */
            value: number;
        };
        /**
         * ParameterValue
         * @description One observed parameter value, rounded by the firmware for GET_PARAMS.
         */
        ParameterValue: {
            /** Name */
            name: string;
            /** Value */
            value: number;
        };
        /**
         * ParameterValues
         * @description Current values from a single GET_PARAMS response.
         */
        ParameterValues: {
            /** Values */
            values: components["schemas"]["ParameterValue"][];
        };
        /**
         * ReadbackFailureKind
         * @enum {string}
         */
        ReadbackFailureKind: "BUSY" | "DEVICE_ERROR" | "PROTOCOL_ERROR";
        /** RecordField */
        RecordField: {
            /**
             * Enum Values
             * @default []
             */
            enum_values?: components["schemas"]["EnumValue"][];
            /** Index */
            index: number;
            /** Name */
            name: string;
            /** Unit */
            unit: string;
            wire_type: components["schemas"]["WireType"];
        };
        /**
         * RecordInterpretation
         * @description Interpretation of one raw record, in the same order as the transaction.
         */
        RecordInterpretation: {
            decoded?: components["schemas"]["DecodedRecord"] | null;
            /** Error */
            error?: string | null;
            status: components["schemas"]["RecordInterpretationStatus"];
        };
        /**
         * RecordInterpretationStatus
         * @enum {string}
         */
        RecordInterpretationStatus: "DECODED" | "SCHEMA_UNAVAILABLE" | "UNKNOWN_SCHEMA" | "INVALID_RECORD";
        /** RecordSchema */
        RecordSchema: {
            /** Fields */
            fields: components["schemas"]["RecordField"][];
            /** Name */
            name: string;
            /** Record Type */
            record_type: string;
            /** Record Version */
            record_version: number;
        };
        /** RecordSchemaRegistry */
        RecordSchemaRegistry: {
            /**
             * Format Version
             * @constant
             */
            format_version: 1;
            /** Schemas */
            schemas: components["schemas"]["RecordSchema"][];
        };
        /**
         * RecordSchemaRetryRequest
         * @description Retry discovery only for the generation observed by the caller.
         */
        RecordSchemaRetryRequest: {
            /** Session Id */
            session_id: number;
        };
        /**
         * RecoveryAction
         * @enum {string}
         */
        RecoveryAction: "NONE" | "RETRY" | "RECONNECT";
        /**
         * SessionIssue
         * @description Structured failure information; recovery action is advisory.
         */
        SessionIssue: {
            kind: components["schemas"]["SessionIssueKind"];
            /** Message */
            message: string;
            recovery: components["schemas"]["RecoveryAction"];
            stage: components["schemas"]["SessionStage"];
        };
        /**
         * SessionIssueKind
         * @enum {string}
         */
        SessionIssueKind: "DEVICE_ERROR" | "PROTOCOL_ERROR" | "INCOMPATIBLE_FIRMWARE" | "TRANSPORT_ERROR" | "INTERNAL_ERROR";
        /**
         * SessionResponse
         * @description Client-facing projection; historical data is never labeled current.
         */
        SessionResponse: {
            /** Active Session Id */
            active_session_id: number | null;
            /** Capabilities */
            capabilities: components["schemas"]["CapabilityState"][];
            command_registry: components["schemas"]["CommandRegistry"] | null;
            current_parameter_values: components["schemas"]["ParameterValues"] | null;
            current_record_schema_registry: components["schemas"]["RecordSchemaRegistry"] | null;
            firmware_info: components["schemas"]["FirmwareInfo"] | null;
            issue: components["schemas"]["SessionIssue"] | null;
            last_confirmed_parameter_values: components["schemas"]["ParameterValues"] | null;
            parameter_freshness: components["schemas"]["ParameterFreshness"];
            parameter_registry: components["schemas"]["ParameterRegistry"] | null;
            /** Permitted Commands */
            permitted_commands: string[];
            /** Retained Session Id */
            retained_session_id: number | null;
            state: components["schemas"]["SessionState"];
        };
        /**
         * SessionStage
         * @enum {string}
         */
        SessionStage: "TRANSPORT" | "FIRMWARE_IDENTIFICATION" | "COMMAND_DISCOVERY" | "PARAMETER_DESCRIPTORS" | "PARAMETER_VALUES" | "PARAMETER_WRITE" | "PARAMETER_READBACK" | "RECORD_SCHEMA_DISCOVERY";
        /**
         * SessionState
         * @enum {string}
         */
        SessionState: "DISCONNECTED" | "INITIALIZING" | "READY" | "DEGRADED" | "FAILED";
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, never>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
        /**
         * WireType
         * @enum {string}
         */
        WireType: "UINT8" | "UINT16" | "UINT32" | "INT16" | "INT32" | "BOOL";
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    get_session_api_v1_session_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
        };
    };
    execute_command_api_v1_session_commands_execute_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CommandExecutionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CommandExecutionResponse"];
                };
            };
            /** @description Command denied by console policy */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Requested session is not operational or is inactive */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Transport transaction failed */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Transport request queue is full */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Transport transaction timed out */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    connect_api_v1_session_connect_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
        };
    };
    disconnect_api_v1_session_disconnect_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
        };
    };
    read_flight_recorder_api_v1_session_flight_recorder_read_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FlightRecorderReadRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FlightRecorderReadResponse"];
                };
            };
            /** @description Session conflict, unavailable capability or recorder not frozen */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Device refused read, invalid payload or transport failed */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Read not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Recorder read timed out */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    rearm_flight_recorder_api_v1_session_flight_recorder_rearm_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FlightRecorderRearmRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FlightRecorderActionResponse"];
                };
            };
            /** @description Session conflict or unavailable action or status schema */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Transport failed; action outcome may be unknown */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Action not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Action or readback timed out; outcome unverified */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    snapshot_flight_recorder_api_v1_session_flight_recorder_snapshot_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FlightRecorderSnapshotRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FlightRecorderActionResponse"];
                };
            };
            /** @description Session conflict or unavailable action or status schema */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Transport failed; action outcome may be unknown */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Action not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Action or readback timed out; outcome unverified */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    get_flight_recorder_status_api_v1_session_flight_recorder_status_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FlightRecorderStatusRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FlightRecorderStatusResponse"];
                };
            };
            /** @description Session conflict or unavailable status command or schema */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Device refused status, invalid payload or transport failed */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Status not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Status read timed out */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    abort_motion_test_api_v1_session_motion_test_abort_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MotionTestAbortRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestActionResponse"];
                };
            };
            /** @description Session conflict or motion test operation unavailable */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Status unavailable or action outcome unknown */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Operation not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Status or action timed out; inspect the error kind */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
        };
    };
    start_motion_test_api_v1_session_motion_test_start_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MotionTestStartRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestActionResponse"];
                };
            };
            /** @description Session conflict or motion test operation unavailable */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Status unavailable or action outcome unknown */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Operation not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Status or action timed out; inspect the error kind */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
        };
    };
    get_motion_test_status_api_v1_session_motion_test_status_get: {
        parameters: {
            query: {
                session_id: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestStatusResponse"];
                };
            };
            /** @description Session conflict or motion test operation unavailable */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Status unavailable or action outcome unknown */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Operation not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
            /** @description Status or action timed out; inspect the error kind */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MotionTestErrorResponse"];
                };
            };
        };
    };
    apply_parameters_api_v1_session_parameters_apply_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ParameterTuningRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ParameterTuningResponse"];
                };
            };
            /** @description Session conflict or parameter tuning unavailable */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Invalid parameter update */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Transport failed; write outcome may be unknown */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Write not admitted to transport */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Transport timed out; write outcome may be unknown */
            504: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    retry_parameters_api_v1_session_parameters_retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ParameterRetryRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retry_record_schemas_api_v1_session_record_schemas_retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RecordSchemaRetryRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    health_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: string;
                    };
                };
            };
        };
    };
}
