"""Smoke test: the pds_tools package skeleton imports and exposes a version."""

import pds_tools


def test_package_importable():
    assert pds_tools.__version__ == "0.1.0"
