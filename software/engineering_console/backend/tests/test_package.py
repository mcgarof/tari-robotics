"""Smoke tests for the backend package."""

from importlib.metadata import version

import tari_engineering


def test_package_version() -> None:
    assert tari_engineering.__version__ == version("tari-engineering")
