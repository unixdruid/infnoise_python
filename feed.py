#!/usr/bin/env python3
# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""feed.py - stream true-random bytes from the Infinite Noise TRNG.

Writes a continuous stream of random bytes to stdout so you can pipe it
into anything, or use --exec to spawn a command and feed the stream straight
into its stdin.

Pipe into another command (stdout):
    ./feed.py | pv > /dev/null            # benchmark throughput
    ./feed.py -n 1M > random.bin          # capture exactly 1 MiB
    ./feed.py | base64                    # endless base64 random
    ./feed.py --multiplier 30 | aplay     # white noise out your speakers

Feed a command's stdin directly (--exec; everything after it is the command):
    ./feed.py --exec wc -c                # (use -n to make it terminate)
    ./feed.py -n 64 --exec xxd
    ./feed.py -n 16M --exec sha256sum

Notes
    * Default output is whitened (key-grade). --raw streams the unwhitened
      bitstream (for analysis only -- biased, not key material).
    * SIZE accepts suffixes: 1024, 64K, 8M, 2G. Omit -n to stream forever.
"""

import argparse
import signal
import subprocess
import sys

from libinfnoise import InfiniteNoise, __version__, __build__, __author__

_EPILOG = "Author: %s\nlibinfnoise %s (build %s)  -  MIT License" % (__author__, __version__, __build__)


def parse_size(s):
    s = s.strip().upper()
    mult = 1
    if s and s[-1] in "KMGT":
        mult = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[s[-1]]
        s = s[:-1]
    return int(float(s) * mult)


def main(argv=None):
    p = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__, epilog=_EPILOG)
    p.add_argument("--version", action="version",
                   version="feed (libinfnoise %s build %s)" % (__version__, __build__))
    p.add_argument("-n", "--bytes", metavar="SIZE", type=parse_size, default=None,
                   help="total bytes to emit (e.g. 64K, 8M); default: forever")
    p.add_argument("--multiplier", type=int, default=10,
                   help="Keccak output multiplier; higher = faster streaming, "
                        "0 = all entropy (default: 10)")
    p.add_argument("--raw", action="store_true",
                   help="stream UNWHITENED output (analysis only)")
    p.add_argument("--serial", help="select device by serial number")
    p.add_argument("--chunk", type=parse_size, default=parse_size("64K"),
                   help="write/flush block size (default: 64K)")
    p.add_argument("--debug", action="store_true",
                   help="print entropy-quality stats to stderr")
    p.add_argument("--exec", dest="exec_cmd", nargs=argparse.REMAINDER,
                   metavar="CMD",
                   help="spawn CMD and feed the stream into its stdin "
                        "(must be the LAST option)")
    args = p.parse_args(argv)

    if args.bytes is not None and args.bytes < 1:
        p.error("--bytes must be >= 1")
    if args.chunk < 1:
        p.error("--chunk must be >= 1")
    if args.multiplier < 0:
        p.error("--multiplier must be >= 0")
    if args.exec_cmd is not None and len(args.exec_cmd) == 0:
        p.error("--exec needs a command")

    # Restore default SIGPIPE so a closed downstream pipe just ends us quietly.
    try:
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    except (AttributeError, ValueError):
        pass

    # Choose the sink: a child process' stdin, or our own stdout.
    proc = None
    if args.exec_cmd:
        proc = subprocess.Popen(args.exec_cmd, stdin=subprocess.PIPE)
        sink = proc.stdin
    else:
        sink = sys.stdout.buffer

    try:
        with InfiniteNoise(serial=args.serial, whiten=not args.raw,
                           debug=args.debug) as trng:
            # Buffer driver blocks up to --chunk before writing, for efficiency.
            buf = bytearray()
            for block in trng.stream(total=args.bytes, raw=args.raw,
                                     multiplier=args.multiplier):
                buf += block
                while len(buf) >= args.chunk:
                    sink.write(buf[:args.chunk])
                    sink.flush()
                    del buf[:args.chunk]
            if buf:
                sink.write(buf)
                sink.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    except OSError as e:
        sys.stderr.write("feed: %s\n" % e)
        return 1
    finally:
        if proc is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
            proc.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
