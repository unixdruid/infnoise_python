# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""healthcheck.py - Infinite Noise Multiplier entropy health checker.

A faithful port of upstream healthcheck.c. It predicts the next INM bit from
the previous N bits, tracks how surprising each observed bit is, and from that
estimates the entropy per bit. If the measured entropy diverges too far from
the theoretical value (log2(K)), the source is considered unhealthy.

Every counter-scaling rule, the stuck-bit sequence limit, and the probability
bookkeeping mirror the C implementation exactly.
"""

import math

# Required accuracy of estimated vs measured entropy (from libinfnoise_private.h)
INM_ACCURACY = 1.03

# Tunables from healthcheck.c
INM_MIN_DATA = 80000
INM_MIN_SAMPLE_SIZE = 100
INM_MAX_SEQUENCE = 20
INM_MAX_COUNT = 1 << 14


class HealthChecker:
    def __init__(self, N, K, debug=False):
        # N: number of previous bits used to predict the next (1..30).
        if N < 1 or N > 30:
            raise ValueError("N must be in 1..30")
        self.debug = debug
        self.N = N
        self.K = K
        self.expected_entropy_per_bit = math.log(K) / math.log(2.0)
        self.prev_bits = 0
        size = 1 << N
        self.ones_even = [0] * size
        self.zeros_even = [0] * size
        self.ones_odd = [0] * size
        self.zeros_odd = [0] * size
        self.total_bits = 0
        self.prev_bit = False
        self.num_sequential_zeros = 0
        self.num_sequential_ones = 0
        self.prev_even = False
        self.prev_odd = False
        self._reset_stats()

    def _reset_stats(self):
        self.num_bits_sampled = 0
        self.current_probability = 1.0
        self.num_bits_of_entropy = 0
        self.entropy_level = 0
        self.total_ones = 0
        self.total_zeros = 0
        self.even_misfires = 0
        self.odd_misfires = 0

    # -- overflow guards (scaleStats / scaleEntropy / scaleZeroOneCounts) --
    def _scale_stats(self):
        for arr in (self.zeros_even, self.ones_even, self.zeros_odd, self.ones_odd):
            for i in range(1 << self.N):
                arr[i] >>= 1

    def _scale_entropy(self):
        if self.num_bits_sampled == INM_MIN_DATA:
            self.num_bits_of_entropy >>= 1
            self.num_bits_sampled >>= 1
            self.even_misfires >>= 1
            self.odd_misfires >>= 1

    def _scale_zero_one_counts(self):
        max_val = max(self.total_zeros, self.total_ones)
        if max_val == INM_MIN_DATA:
            self.total_zeros >>= 1
            self.total_ones >>= 1

    # -- estimators --
    def estimate_entropy_per_bit(self):
        if self.num_bits_sampled == 0:
            return 0.0
        return self.num_bits_of_entropy / self.num_bits_sampled

    def estimate_K(self):
        return pow(2.0, self.estimate_entropy_per_bit())

    def ok_to_use_data(self):
        entropy = self.estimate_entropy_per_bit()
        return (self.total_bits >= INM_MIN_DATA
                and entropy * INM_ACCURACY >= self.expected_entropy_per_bit
                and entropy / INM_ACCURACY <= self.expected_entropy_per_bit)

    def get_entropy_level(self):
        return self.entropy_level

    def clear_entropy_level(self):
        self.entropy_level = 0

    def entropy_on_target(self, entropy, num_bits):
        expected = int(num_bits * self.expected_entropy_per_bit)
        return expected < entropy * INM_ACCURACY

    # -- the core: called once per generated bit (inmHealthCheckAddBit) --
    def add_bit(self, even_bit, odd_bit, even):
        if even:
            bit = even_bit
            self.even_misfires += (even_bit != self.prev_even)
        else:
            bit = odd_bit
            self.odd_misfires += (odd_bit != self.prev_odd)
        self.prev_even = even_bit
        self.prev_odd = odd_bit
        self.total_bits += 1

        # Faithful to inmHealthCheckAddBit: emit stats every ~1M bits.
        if self.debug and (self.total_bits & 0xFFFFF) == 0:
            import sys
            denom = self.total_zeros + self.total_ones
            sampled = self.num_bits_sampled or 1
            sys.stderr.write(
                "Generated %d bits.  %s to use data.  Estimated entropy per "
                "bit: %f, estimated K: %f\n" % (
                    self.total_bits,
                    "OK" if self.ok_to_use_data() else "NOT OK",
                    self.estimate_entropy_per_bit(), self.estimate_K()))
            sys.stderr.write(
                "num1s:%f%%, even misfires:%f%%, odd misfires:%f%%\n" % (
                    self.total_ones * 100.0 / (denom or 1),
                    self.even_misfires * 100.0 / sampled,
                    self.odd_misfires * 100.0 / sampled))
            sys.stderr.flush()

        mask = (1 << self.N) - 1
        self.prev_bits = (self.prev_bits << 1) & mask
        if self.prev_bit:
            self.prev_bits |= 1
        self.prev_bit = bit

        if self.num_bits_sampled > 100:
            if bit:
                self.total_ones += 1
                self.num_sequential_ones += 1
                self.num_sequential_zeros = 0
                if self.num_sequential_ones > INM_MAX_SEQUENCE:
                    raise RuntimeError(
                        "Maximum sequence of %d 1's exceeded" % INM_MAX_SEQUENCE)
            else:
                self.total_zeros += 1
                self.num_sequential_zeros += 1
                self.num_sequential_ones = 0
                if self.num_sequential_zeros > INM_MAX_SEQUENCE:
                    raise RuntimeError(
                        "Maximum sequence of %d 0's exceeded" % INM_MAX_SEQUENCE)

        if even:
            zeros = self.zeros_even[self.prev_bits]
            ones = self.ones_even[self.prev_bits]
        else:
            zeros = self.zeros_odd[self.prev_bits]
            ones = self.ones_odd[self.prev_bits]
        total = zeros + ones
        if bit:
            if ones != 0:
                self.current_probability *= ones / total
        else:
            if zeros != 0:
                self.current_probability *= zeros / total

        while self.current_probability <= 0.5:
            self.current_probability *= 2.0
            self.num_bits_of_entropy += 1
            if self.ok_to_use_data():
                self.entropy_level += 1

        self.num_bits_sampled += 1

        if bit:
            if even:
                self.ones_even[self.prev_bits] += 1
                if self.ones_even[self.prev_bits] == INM_MAX_COUNT:
                    self._scale_stats()
            else:
                self.ones_odd[self.prev_bits] += 1
                if self.ones_odd[self.prev_bits] == INM_MAX_COUNT:
                    self._scale_stats()
        else:
            if even:
                self.zeros_even[self.prev_bits] += 1
                if self.zeros_even[self.prev_bits] == INM_MAX_COUNT:
                    self._scale_stats()
            else:
                self.zeros_odd[self.prev_bits] += 1
                if self.zeros_odd[self.prev_bits] == INM_MAX_COUNT:
                    self._scale_stats()

        self._scale_entropy()
        self._scale_zero_one_counts()
        return True

    def stats(self):
        """Snapshot of the health checker, for monitoring/reporting."""
        denom = self.total_zeros + self.total_ones
        sampled = self.num_bits_sampled or 1
        return {
            "total_bits": self.total_bits,
            "ok": self.ok_to_use_data(),
            "entropy_per_bit": self.estimate_entropy_per_bit(),
            "expected_entropy_per_bit": self.expected_entropy_per_bit,
            "estimated_K": self.estimate_K(),
            "design_K": self.K,
            "ones_pct": self.total_ones * 100.0 / (denom or 1),
            "even_misfire_pct": self.even_misfires * 100.0 / sampled,
            "odd_misfire_pct": self.odd_misfires * 100.0 / sampled,
        }
