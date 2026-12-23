# Acquisition timestamp in the producer's monotonic clock.
uint64 source_timestamp_us

# Producer session and sample sequence.
uint32 session_id
uint32 sequence_id

# Attitude in radians.
float32 pitch
float32 yaw

# Angular rates in radians per second.
float32 pitch_rate
float32 yaw_rate

# Wheel angular velocities in radians per second.
float32 left_wheel_velocity
float32 right_wheel_velocity
