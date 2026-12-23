"""Strict numeric encoding shared by record metadata and payload parsers."""

import re

from tari_engineering.models.record_schema import WireType
from tari_engineering.protocol.errors import ProtocolError

_INTEGER = re.compile(r"-?[0-9]+")


def parse_integer(token: str, low: int, high: int) -> int:
    # All currently supported wire types are at most 32 bits.
    if len(token) > 11 or not _INTEGER.fullmatch(token):
        raise ProtocolError(f"Invalid integer token: {token!r}")
    if low >= 0 and token.startswith("-"):
        raise ProtocolError(f"Unexpected sign: {token!r}")
    value = int(token)
    if not low <= value <= high:
        raise ProtocolError(f"Integer outside wire range: {token!r}")
    return value


def parse_wire_value(token: str, wire_type: WireType) -> int | bool:
    if wire_type == WireType.BOOL:
        if token not in ("0", "1"):
            raise ProtocolError(f"Invalid boolean token: {token!r}")
        return token == "1"
    return parse_integer(token, *wire_type.bounds)
