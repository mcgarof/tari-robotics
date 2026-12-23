"""Run the local Engineering Console backend with an explicit serial port."""

import argparse
from collections.abc import Sequence

import uvicorn

from tari_engineering.session_api import create_app
from tari_engineering.transport.serial_config import SerialConfig
from tari_engineering.transport.serial_transport import SerialTransport


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", required=True, help="STM32 debug serial port, e.g. /dev/ttyACM1")
    parser.add_argument("--baudrate", type=int, help="Serial baud rate (default: 115200)")
    args = parser.parse_args(argv)
    try:
        config = (
            SerialConfig(port=args.port)
            if args.baudrate is None
            else SerialConfig(port=args.port, baudrate=args.baudrate)
        )
    except ValueError as exc:
        parser.error(str(exc))

    app = create_app(lambda: SerialTransport(config))
    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1)


if __name__ == "__main__":
    main()
