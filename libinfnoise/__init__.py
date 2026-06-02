# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""libinfnoise - driver for the Infinite Noise TRNG.

Drives the FT240X chip via ctypes against the system libftdi1 library.
Faithful, math-verified port of the upstream C driver.

    from libinfnoise import InfiniteNoise

    with InfiniteNoise() as trng:
        key = trng.read(32)

    for dev in InfiniteNoise.list_devices():
        print(dev["serial"])

The implementation lives in the `modules` subpackage (keccak, healthcheck,
bindings, driver); `libinfnoise.libinfnoise` ties it together as the
`InfiniteNoise` facade re-exported here.
"""

__author__ = "Benjamin Fries (https://github.com/unixdruid)"
__version__ = "1.0"
__build__ = "202606022124"

from .libinfnoise import InfiniteNoise
from .modules.bindings import list_devices

__all__ = ["InfiniteNoise", "list_devices", "__version__", "__build__", "__author__"]
