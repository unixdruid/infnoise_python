# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""libinfnoise.py - high-level library for the Infinite Noise TRNG.

Drives the FT240X chip through ctypes against the system libftdi1 library.
The heavy lifting
lives in the `modules` package (keccak, healthcheck, bindings, driver); this
file ties it together behind one friendly class.

    from libinfnoise import InfiniteNoise

    with InfiniteNoise() as trng:
        key  = trng.read(32)              # 32 whitened bytes (key material)
        more = trng.read(1024, multiplier=20)
        raw  = trng.read(64, raw=True)    # raw bitstream (analysis only)

    for dev in InfiniteNoise.list_devices():
        print(dev["serial"])
"""

from .modules.driver import InfnoiseDriver
from .modules.bindings import list_devices as _list_devices


class InfiniteNoise:
    """A connected Infinite Noise TRNG.

    Parameters
    ----------
    serial : str, optional
        Select a specific device by serial number (see list_devices()).
    whiten : bool
        Initialize the Keccak sponge for whitened output (default True).
        Set False only if you exclusively want raw reads.
    debug : bool
        Print health-checker statistics to stderr.
    """

    def __init__(self, serial=None, whiten=True, debug=False):
        self._drv = InfnoiseDriver(serial=serial, keccak=whiten, debug=debug)

    # -- reading --
    def read(self, n, raw=False, multiplier=10):
        """Return exactly n bytes.

        raw=False (default): whitened, cryptographically conditioned output
            suitable for key material. `multiplier` sets how much output is
            squeezed per 512 raw bits (0 = only as many bytes as measured
            entropy; >=1 = 256*multiplier bits per batch).
        raw=True: unwhitened INM bytes -- for analysis ONLY, never as a key.
        """
        return self._drv.read(n, raw=raw, multiplier=multiplier)

    def stream(self, total=None, raw=False, multiplier=10):
        """Yield random byte blocks, lazily, for piping/streaming.

        total=None streams forever; otherwise stops after exactly `total`
        bytes (the final block is trimmed so the total is exact). Use a high
        `multiplier` for throughput -- it amortizes each hardware sample over
        more whitened output.
        """
        produced = 0
        for block in self._drv.blocks(raw=raw, multiplier=multiplier):
            if total is not None and produced + len(block) >= total:
                yield block[:total - produced]
                return
            produced += len(block)
            yield block

    # -- health / status --
    @property
    def entropy_this_time(self):
        """Measured entropy (bytes) of the most recent 512-bit sample."""
        return self._drv.entropy_this_time

    @property
    def expected_entropy_per_bit(self):
        return self._drv.health.expected_entropy_per_bit

    def estimate_entropy_per_bit(self):
        return self._drv.health.estimate_entropy_per_bit()

    def estimate_K(self):
        """Estimated INM gain K (design value is ~1.84)."""
        return self._drv.health.estimate_K()

    def health_stats(self):
        """Snapshot dict of the entropy health checker."""
        return self._drv.health.stats()

    # -- discovery --
    @staticmethod
    def list_devices():
        """List connected Infinite Noise TRNGs as dicts."""
        return _list_devices()

    # -- lifecycle --
    def close(self):
        self._drv.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
