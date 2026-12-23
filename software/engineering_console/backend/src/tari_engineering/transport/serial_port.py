"""Minimal serial port interface required by the transport."""

from collections.abc import Callable
from typing import Protocol

import serial

from tari_engineering.transport.serial_config import SerialConfig


class SerialPort(Protocol):
    """Define the serial operations required by the worker."""

    timeout: float | None
    write_timeout: float | None

    @property
    def in_waiting(self) -> int:
        """Return the number of bytes available for reading."""
        ...

    def read(self, size: int = 1) -> bytes:
        """Read bytes from the serial connection."""
        ...

    def write(self, data: bytes) -> int:
        """Write bytes to the serial connection."""
        ...

    def close(self) -> None:
        """Close the serial connection."""
        ...


type SerialPortFactory = Callable[[SerialConfig], SerialPort]


def create_serial_port(config: SerialConfig) -> SerialPort:
    """Create and open a physical serial connection."""
    return serial.Serial(
        port=config.port,
        baudrate=config.baudrate,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=config.read_timeout_s,
        write_timeout=config.write_timeout_s,
        xonxoff=False,
        rtscts=False,
        dsrdtr=False,
        exclusive=config.exclusive,
    )
