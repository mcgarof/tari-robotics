"""Shared validation for request-response transports."""

import math

from tari_engineering.transport.response import command_identifier


def validate_request(command: str, timeout_s: float) -> None:
    """Validate request parameters before queue submission."""
    command_identifier(command)
    validate_timeout(timeout_s)


def validate_timeout(timeout_s: float) -> None:
    """Validate a transaction time budget."""
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout_s must be finite and positive")
