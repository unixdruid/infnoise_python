#!/usr/bin/env python3
# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""keygen.py - generate keys / random bytes from the Infinite Noise TRNG.

Reads random bytes from the device and prints them as a key in the encoding
you choose (hex, base64, base32, raw, ...). -n sets the length, -c makes
several keys at once, -o writes to a file.

Methods
    whitened (default)   Keccak-conditioned output  -> use for key material
    --raw                UNWHITENED bitstream        -> analysis ONLY
    --multiplier <v>     256*v bits squeezed per 512 raw bits;
                        0 = emit only as many bytes as measured entropy
    --serial <s>         select a device by serial number
    --debug              print entropy-quality stats to stderr

Utility
    --list-devices       list connected TRNGs and exit

Examples
    ./keygen.py                              # 32 bytes (256-bit), hex
    ./keygen.py -n 16 -f base64              # 128-bit key, base64
    ./keygen.py -n 32 -c 5                   # five 256-bit keys
    ./keygen.py -n 64 -f raw > key.bin       # raw binary to a file
    ./keygen.py --raw -n 64 -f hex           # unwhitened sample (analysis)
    ./keygen.py --multiplier 0 -n 32         # all-entropy mode
    ./keygen.py --list-devices
"""

import argparse
import base64
import sys

from libinfnoise import InfiniteNoise, __version__, __build__, __author__

_EPILOG = "Author: %s\nlibinfnoise %s (build %s)  -  MIT License" % (__author__, __version__, __build__)


def encode(data, fmt):
    if fmt == "raw":
        return data
    if fmt == "hex":
        return data.hex()
    if fmt == "HEX":
        return data.hex().upper()
    if fmt == "base64":
        return base64.b64encode(data).decode()
    if fmt == "base64url":
        return base64.urlsafe_b64encode(data).decode().rstrip("=")
    if fmt == "base32":
        return base64.b32encode(data).decode()
    if fmt == "bits":
        return "".join(f"{b:08b}" for b in data)
    raise ValueError(fmt)


def main(argv=None):
    p = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__, epilog=_EPILOG)
    p.add_argument("-n", "--bytes", type=int, default=32,
                   help="key length in bytes (default: 32 = 256 bit)")
    p.add_argument("-c", "--count", type=int, default=1,
                   help="number of keys to generate (default: 1)")
    p.add_argument("-f", "--format",
                   choices=["hex", "HEX", "base64", "base64url", "base32",
                            "bits", "raw"],
                   default="hex", help="output format (default: hex)")
    p.add_argument("-o", "--output", metavar="FILE",
                   help="write to FILE instead of stdout")
    p.add_argument("--version", action="version",
                   version="keygen (libinfnoise %s build %s)" % (__version__, __build__))
    p.add_argument("--raw", action="store_true",
                   help="UNWHITENED output (analysis only, not key material)")
    p.add_argument("--multiplier", type=int, default=10,
                   help="Keccak output multiplier; 0 = all entropy (default: 10)")
    p.add_argument("--serial", help="select device by serial number")
    p.add_argument("--debug", action="store_true",
                   help="print entropy-quality stats to stderr")
    p.add_argument("--list-devices", action="store_true",
                   help="list connected TRNG devices and exit")
    args = p.parse_args(argv)

    if args.list_devices:
        devs = InfiniteNoise.list_devices()
        if not devs:
            print("No Infinite Noise TRNG found.", file=sys.stderr)
            return 1
        for i, d in enumerate(devs):
            print("ID: %d, Manufacturer: %s, Description: %s, Serial: %s"
                  % (i, d["manufacturer"], d["description"], d["serial"]))
        return 0

    if args.bytes < 1:
        p.error("--bytes must be >= 1")
    if args.count < 1:
        p.error("--count must be >= 1")
    if args.multiplier < 0:
        p.error("--multiplier must be >= 0")
    if args.raw and args.format != "raw":
        sys.stderr.write("warning: --raw output is biased; not valid key "
                         "material. Use it for analysis only.\n")

    binary = (args.format == "raw")
    out_file = None
    try:
        if args.output:
            out_file = open(args.output, "wb" if binary else "w")
        sink = out_file if out_file else (sys.stdout.buffer if binary
                                          else sys.stdout)
        with InfiniteNoise(serial=args.serial, whiten=not args.raw,
                           debug=args.debug) as trng:
            for _ in range(args.count):
                data = trng.read(args.bytes, raw=args.raw,
                                 multiplier=args.multiplier)
                out = encode(data, args.format)
                if binary:
                    sink.write(out)
                else:
                    sink.write(out + "\n")
    except OSError as e:
        sys.stderr.write("keygen: %s\n" % e)
        return 1
    finally:
        if out_file:
            out_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
