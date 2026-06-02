#!/usr/bin/env python3
# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""health.py - run the Infinite Noise TRNG health/sanity check.

Samples the device, runs the entropy health checker, and reports the measured
entropy per bit, the estimated gain K, bit balance and misfire rates, then
gives a clear verdict. It inspects quality only -- no random data is emitted.

Examples
    ./health.py                 # sample until OK (or a problem), print verdict
    ./health.py --watch         # live monitor: refresh stats until Ctrl-C
    ./health.py --bits 2M       # sample exactly 2,000,000 bits, then report
    ./health.py --json          # machine-readable single snapshot
    ./health.py --serial 1337-XXXX
"""

import argparse
import sys
import time

from libinfnoise import InfiniteNoise, __version__, __build__, __author__

_EPILOG = "Author: %s\nlibinfnoise %s (build %s)  -  MIT License" % (__author__, __version__, __build__)


def parse_count(s):
    s = s.strip().upper()
    mult = 1
    if s and s[-1] in "KMG":
        mult = {"K": 1000, "M": 1000000, "G": 1000000000}[s[-1]]
        s = s[:-1]
    return int(float(s) * mult)


def fmt(st):
    verdict = "OK  (healthy)" if st["ok"] else "NOT OK (needs more data / unhealthy)"
    return (
        "bits sampled : {total_bits}\n"
        "entropy/bit  : {epb:.4f}  (expected {exp:.4f}, design K={dk})\n"
        "estimated K  : {ek:.4f}\n"
        "ones         : {ones:.3f}%   (ideal 50%)\n"
        "even misfires: {em:.3f}%\n"
        "odd  misfires: {om:.3f}%\n"
        "verdict      : {verdict}"
    ).format(
        total_bits=st["total_bits"], epb=st["entropy_per_bit"],
        exp=st["expected_entropy_per_bit"], dk=st["design_K"],
        ek=st["estimated_K"], ones=st["ones_pct"], em=st["even_misfire_pct"],
        om=st["odd_misfire_pct"], verdict=verdict)


def main(argv=None):
    p = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__, epilog=_EPILOG)
    p.add_argument("--version", action="version",
                   version="health (libinfnoise %s build %s)" % (__version__, __build__))
    p.add_argument("--bits", type=parse_count, default=None,
                   help="sample exactly this many bits then report (e.g. 2M); "
                        "default: until the checker reaches a verdict")
    p.add_argument("--watch", action="store_true",
                   help="live monitor; refresh until Ctrl-C")
    p.add_argument("--interval", type=float, default=0.5,
                   help="--watch refresh interval in seconds (default: 0.5)")
    p.add_argument("--json", action="store_true",
                   help="emit one JSON snapshot and exit")
    p.add_argument("--serial", help="select device by serial number")
    p.add_argument("--debug", action="store_true",
                   help="also emit the per-1M-bit C-style debug lines to stderr")
    args = p.parse_args(argv)

    # whiten=False: we only need raw sampling for the health checker.
    try:
        trng = InfiniteNoise(serial=args.serial, whiten=False, debug=args.debug)
    except OSError as e:
        sys.stderr.write("health: %s\n" % e)
        return 1

    health = trng._drv.health
    BUFLEN = 512
    try:
        # The constructor already warmed up past INM_MIN_DATA, so it is OK.
        if args.json:
            import json
            print(json.dumps(health.stats(), indent=2))
            return 0

        if args.watch:
            try:
                while True:
                    trng._drv._read_data(raw=True, multiplier=1)
                    sys.stdout.write("\x1b[2J\x1b[H")   # clear screen
                    print("Infinite Noise TRNG - live health monitor "
                          "(Ctrl-C to stop)\n")
                    print(fmt(health.stats()))
                    sys.stdout.flush()
                    time.sleep(args.interval)
            except KeyboardInterrupt:
                print()
                return 0

        # one-shot: optionally sample more bits, then print a single report
        if args.bits:
            while health.total_bits < args.bits:
                trng._drv._read_data(raw=True, multiplier=1)
                if trng._drv.error_flag:
                    sys.stderr.write("health: %s\n" % trng._drv.message)
                    return 1
        print(fmt(health.stats()))
        return 0 if health.stats()["ok"] else 2
    finally:
        trng.close()


if __name__ == "__main__":
    sys.exit(main())
