# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""keccak.py - Keccak-F[1600] sponge.

A faithful, bit-exact port of the upstream KeccakF-1600-reference.c used by the
Infinite Noise driver. Verified against the canonical Keccak-f[1600] round
constants, rho offsets, and the all-zero-state permutation test vector
(lane[0] == 0xF1258F7940E1DDE7).

Public surface mirrors the C interface:
    KeccakInitialize()         -> done in __init__ (constants are computed)
    KeccakInitializeState()    -> initialize_state()
    KeccakAbsorb(state, d, n)  -> absorb(data, lane_count)
    KeccakExtract(state, n)    -> extract(lane_count)
    KeccakPermutation(state)   -> permutation()
"""

MASK64 = (1 << 64) - 1

KECCAK_PERMUTATION_SIZE_IN_BYTES = 200   # 1600 bits
NR_ROUNDS = 24
NR_LANES = 25


class Keccak:
    def __init__(self):
        self.round_constants = [0] * NR_ROUNDS
        self.rho_offsets = [0] * NR_LANES
        self._init_round_constants()
        self._init_rho_offsets()
        self.state = bytearray(KECCAK_PERMUTATION_SIZE_IN_BYTES)

    # -- index / rotate helpers (index(x,y) and ROL64 from the C macros) --
    @staticmethod
    def _index(x, y):
        return (x % 5) + 5 * (y % 5)

    @staticmethod
    def _rol64(a, offset):
        if offset == 0:
            return a & MASK64
        return ((a << offset) | (a >> (64 - offset))) & MASK64

    # -- LFSR86540: primitive polynomial x^8+x^6+x^5+x^4+1 --
    @staticmethod
    def _lfsr86540(lfsr):
        result = (lfsr & 0x01) != 0
        if lfsr & 0x80:
            lfsr = ((lfsr << 1) ^ 0x71) & 0xFF
        else:
            lfsr = (lfsr << 1) & 0xFF
        return result, lfsr

    def _init_round_constants(self):
        lfsr = 0x01
        for i in range(NR_ROUNDS):
            rc = 0
            for j in range(7):
                bit_position = (1 << j) - 1          # 2^j - 1
                bit, lfsr = self._lfsr86540(lfsr)
                if bit:
                    rc ^= (1 << bit_position)
            self.round_constants[i] = rc & MASK64

    def _init_rho_offsets(self):
        self.rho_offsets[self._index(0, 0)] = 0
        x, y = 1, 0
        for t in range(24):
            self.rho_offsets[self._index(x, y)] = ((t + 1) * (t + 2) // 2) % 64
            # newX = y, newY = 2x+3y (RHS uses the old x, y simultaneously)
            x, y = y % 5, (2 * x + 3 * y) % 5

    # -- the five step mappings, applied for 24 rounds --
    def _permutation_on_words(self, A):
        idx = self._index
        rol = self._rol64
        rho = self.rho_offsets
        rc = self.round_constants
        for rnd in range(NR_ROUNDS):
            # theta
            C = [0] * 5
            for xx in range(5):
                c = 0
                for yy in range(5):
                    c ^= A[idx(xx, yy)]
                C[xx] = c
            D = [rol(C[(xx + 1) % 5], 1) ^ C[(xx + 4) % 5] for xx in range(5)]
            for xx in range(5):
                d = D[xx]
                for yy in range(5):
                    A[idx(xx, yy)] ^= d
            # rho
            for xx in range(5):
                for yy in range(5):
                    p = idx(xx, yy)
                    A[p] = rol(A[p], rho[p])
            # pi
            tempA = A[:]
            for xx in range(5):
                for yy in range(5):
                    A[idx(yy, 2 * xx + 3 * yy)] = tempA[idx(xx, yy)]
            # chi
            for yy in range(5):
                row = [A[idx(xx, yy)] for xx in range(5)]
                for xx in range(5):
                    A[idx(xx, yy)] = (row[xx]
                                      ^ ((~row[(xx + 1) % 5]) & row[(xx + 2) % 5])) & MASK64
            # iota
            A[idx(0, 0)] ^= rc[rnd]

    def permutation(self):
        """KeccakPermutation: little-endian interpretation of the state bytes."""
        A = [int.from_bytes(self.state[i * 8:i * 8 + 8], "little")
             for i in range(NR_LANES)]
        self._permutation_on_words(A)
        out = bytearray()
        for word in A:
            out += (word & MASK64).to_bytes(8, "little")
        self.state = out

    def initialize_state(self):
        """KeccakInitializeState: zero the 1600-bit state."""
        self.state = bytearray(KECCAK_PERMUTATION_SIZE_IN_BYTES)

    def absorb(self, data, lane_count):
        """KeccakAbsorb: XOR lane_count*8 bytes into the state, then permute."""
        n = lane_count * 8
        for i in range(n):
            self.state[i] ^= data[i]
        self.permutation()

    def extract(self, lane_count):
        """KeccakExtract: return the first lane_count*8 state bytes."""
        return bytes(self.state[:lane_count * 8])
