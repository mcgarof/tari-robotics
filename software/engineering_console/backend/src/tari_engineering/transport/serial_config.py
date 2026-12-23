"""Configuration for the serial transport."""

import math
from dataclasses import dataclass

from tari_engineering.transport.event_queue import DEFAULT_EVENT_QUEUE_CAPACITY


@dataclass(frozen=True, slots=True)
class SerialConfig:
    """Define serial connection and worker configuration."""

    port: str
    baudrate: int = 115200
    read_timeout_s: float = 0.05
    write_timeout_s: float = 0.1
    queue_capacity: int = 8
    worker_poll_interval_s: float = 0.1
    max_line_bytes: int = 1024
    exclusive: bool = True
    shutdown_timeout_s: float = 5.0
    startup_timeout_s: float = 5.0
    event_queue_capacity: int = DEFAULT_EVENT_QUEUE_CAPACITY

    def __post_init__(self) -> None:
        """Validate configuration values."""
        if not self.port.strip():
            raise ValueError("port must not be empty")

        if type(self.baudrate) is not int or self.baudrate <= 0:
            raise ValueError("baudrate must be a positive integer")

        if type(self.queue_capacity) is not int or self.queue_capacity <= 0:
            raise ValueError("queue_capacity must be a positive integer")

        if type(self.event_queue_capacity) is not int or self.event_queue_capacity <= 0:
            raise ValueError("event_queue_capacity must be a positive integer")

        if type(self.max_line_bytes) is not int or self.max_line_bytes <= 0:
            raise ValueError("max_line_bytes must be a positive integer")

        for name in (
            "read_timeout_s",
            "write_timeout_s",
            "worker_poll_interval_s",
            "shutdown_timeout_s",
            "startup_timeout_s",
        ):
            value = getattr(self, name)

            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
