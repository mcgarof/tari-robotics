"""Export the HTTP contract without opening a transport or running a server."""

import json

from tari_engineering.session_api import create_app


def main() -> None:
    print(json.dumps(create_app().openapi(), sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
