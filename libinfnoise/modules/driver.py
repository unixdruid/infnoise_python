# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""driver.py - low-level Infinite Noise Multiplier driver.

A faithful port of upstream libinfnoise.c. Drives the FT240X in synchronous
bit-bang mode through modules.bindings, extracts one INM bit per byte read,
feeds the health checker, and optionally whitens the result with Keccak.

This is the engine. The high-level, user-facing facade is the `InfiniteNoise`
class in ../libinfnoise.py.
"""

import ctypes
import time

from .bindings import Ftdi, INFNOISE_VENDOR_ID, INFNOISE_PRODUCT_ID
from .healthcheck import HealthChecker, INM_ACCURACY
from .keccak import Keccak

# --- constants from libinfnoise_private.h / libinfnoise.c ---
BUFLEN = 512                       # FT240X buffer; must be a multiple of 64
PREDICTION_BITS = 14               # bits used to predict the next INM bit
MAX_MICROSEC_FOR_SAMPLES = 5000    # discard a sample read that took too long
DESIGN_K = 1.84                    # gain of the two op-amp stages in the INM

BITMODE_SYNCBB = 0x4               # FTDI synchronous bit-bang

# FT240X pin assignments
COMP1 = 1
COMP2 = 4
SWEN1 = 2
SWEN2 = 0
# Every data-bus bit is an output except COMP1 and COMP2.
MASK = 0xFF & ~(1 << COMP1) & ~(1 << COMP2)   # 0xED


class InfnoiseDriver:
    """Direct FT240X driver. Use `InfiniteNoise` for a friendlier interface."""

    def __init__(self, serial=None, keccak=True, debug=False):
        self.debug = debug
        self.message = ""
        self.error_flag = False
        self.entropy_this_time = 0
        self.keccak_bytes_given = 0
        self.use_keccak = keccak

        # prepareOutputBuffer: alternate SWEN1 / SWEN2 to clock the INM.
        out = bytearray(BUFLEN)
        for i in range(0, BUFLEN, 2):
            out[i] = (1 << SWEN1)
            out[i + 1] = (1 << SWEN2)
        self._out_buf = (ctypes.c_ubyte * BUFLEN).from_buffer(out)
        self._in_buf = (ctypes.c_ubyte * BUFLEN)()

        self.health = HealthChecker(PREDICTION_BITS, DESIGN_K, debug)
        self.keccak = Keccak() if keccak else None

        self.ftdi = Ftdi()

        # Open can require two attempts -- mirrors the C driver comment.
        if not self._initialize_usb(serial):
            if not self._initialize_usb(serial):
                self.ftdi.close()
                raise OSError(self.message or "Can't open Infinite Noise TRNG")

        if keccak:
            self.keccak.initialize_state()

        # Warm up until the health checker has enough data.
        max_warmup = 5000
        rounds = 0
        while not self.health.ok_to_use_data():
            self._read_data(raw=True, multiplier=1)
            if self.error_flag:
                self.ftdi.close()
                raise OSError(self.message or "TRNG read error during warmup")
            rounds += 1
            if rounds > max_warmup:
                self.ftdi.close()
                raise OSError("Unable to collect enough entropy to "
                              "initialize health checker.")

    # ---- USB init (initializeUSB) ----
    def _initialize_usb(self, serial):
        rc = self.ftdi.open(INFNOISE_VENDOR_ID, INFNOISE_PRODUCT_ID, serial)
        if rc < 0:
            self.message = ("Can't open Infinite Noise Multiplier (%s). "
                            "Device busy (infnoise.service?), unplugged, "
                            "wrong serial, or missing permissions."
                            % self.ftdi.error_string())
            return False
        if self.ftdi.set_baudrate(30000) < 0:
            self.message = "Setting baud rate failed: %s" % self.ftdi.error_string()
            return False
        if self.ftdi.set_bitmode(MASK, BITMODE_SYNCBB) < 0:
            self.message = "Can't enable bit-bang mode: %s" % self.ftdi.error_string()
            return False
        # Verify we can write and read 64 bytes.
        test = (ctypes.c_ubyte * 64)()
        if self.ftdi.write(test, 64) != 64:
            self.message = "USB write failed: %s" % self.ftdi.error_string()
            return False
        if self.ftdi.read_into(test, 0, 64) != 64:
            self.message = "USB read failed: %s" % self.ftdi.error_string()
            return False
        return True

    # ---- read BUFLEN bytes of raw clocked samples ----
    def _read_512(self):
        if self.ftdi.write(self._out_buf, BUFLEN) != BUFLEN:
            self.message = "USB write failed"
            self.error_flag = True
            return False
        got = 0
        while got < BUFLEN:
            n = self.ftdi.read_into(self._in_buf, got, BUFLEN - got)
            if n < 0:
                self.message = "USB read failed: %s" % self.ftdi.error_string()
                self.error_flag = True
                return False
            if n == 0:
                continue        # nothing buffered yet; retry
            got += n
        return True

    # ---- extractBytes: one INM bit per input byte ----
    def _extract_bytes(self):
        self.health.clear_entropy_level()
        in_buf = self._in_buf
        out = bytearray(BUFLEN // 8)      # 64 bytes
        for i in range(BUFLEN // 8):
            byte = 0
            base = i * 8
            for j in range(8):
                val = in_buf[base + j]
                even_bit = (val >> COMP2) & 1
                odd_bit = (val >> COMP1) & 1
                even = bool(j & 1)        # use the even bit when j is odd
                bit = even_bit if even else odd_bit
                byte = ((byte << 1) | bit) & 0xFF
                self.health.add_bit(even_bit, odd_bit, even)
            out[i] = byte
        return out, self.health.get_entropy_level()

    # ---- processBytes: whiten / multiply ----
    def _process_bytes(self, data64, entropy, raw, multiplier):
        cap = self.health.expected_entropy_per_bit * BUFLEN / INM_ACCURACY
        if entropy > cap:
            entropy = int(cap)
        if raw:
            return bytes(data64[:BUFLEN // 8]), entropy   # 64 raw bytes
        # Absorb all 512 bits (8 lanes) before squeezing -> instant reseed.
        self.keccak.absorb(data64, BUFLEN // 64)          # laneCount = 8
        if multiplier == 0:
            extracted = self.keccak.extract((entropy + 63) // 64)
            return extracted[:entropy // 8], entropy
        # multiplier >= 1: emit 256*multiplier bits, in chunks of <= 1024 bits.
        self.keccak_bytes_given = multiplier * 256 // 8
        to_write = 1024 // 8
        if to_write > self.keccak_bytes_given:
            to_write = self.keccak_bytes_given
        result = self.keccak.extract(to_write // 8)
        self.keccak.permutation()
        self.keccak_bytes_given -= to_write
        return result[:to_write], entropy

    # ---- one driver step (readData) ----
    def _read_data(self, raw, multiplier):
        if self.keccak_bytes_given == 0:
            start = time.perf_counter()
            if not self._read_512():
                return b""
            if (time.perf_counter() - start) * 1e6 > MAX_MICROSEC_FOR_SAMPLES:
                return b""                # too slow -> discard this sample
            try:
                data64, entropy = self._extract_bytes()
            except RuntimeError as e:
                self.message = str(e)
                self.error_flag = True
                return b""
            self.entropy_this_time = entropy
            if not (self.health.ok_to_use_data()
                    and self.health.entropy_on_target(entropy, BUFLEN)):
                return b""
            out, _ = self._process_bytes(data64, entropy, raw, multiplier)
            return out
        # squeeze remaining bytes from the sponge
        to_write = 1024 // 8
        if to_write > self.keccak_bytes_given:
            to_write = self.keccak_bytes_given
        result = self.keccak.extract(to_write // 8)
        self.keccak.permutation()
        self.keccak_bytes_given -= to_write
        return result[:to_write]

    # ---- public read ----
    def read(self, n, raw=False, multiplier=10):
        """Return exactly n bytes from the TRNG."""
        if raw:
            multiplier = 1
        buf = bytearray()
        while len(buf) < n:
            chunk = self._read_data(raw=raw, multiplier=multiplier)
            if self.error_flag:
                raise OSError(self.message or "TRNG read error")
            buf += chunk
        return bytes(buf[:n])

    def blocks(self, raw=False, multiplier=10):
        """Yield native-sized byte blocks forever (lossless, for streaming)."""
        if raw:
            multiplier = 1
        while True:
            chunk = self._read_data(raw=raw, multiplier=multiplier)
            if self.error_flag:
                raise OSError(self.message or "TRNG read error")
            if chunk:
                yield chunk

    def close(self):
        self.ftdi.close()
