#!/usr/bin/env python3
# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""kfeed.py - feed TRNG entropy into the Linux kernel pool.

Reads whitened bytes from the device and submits them to the kernel via the
RNDADDENTROPY ioctl on /dev/random, crediting entropy. Needs root.

Testing without root
    ./kfeed.py --dry-run -n 256       # build & print the exact ioctl payloads,
                                      # crediting math, no kernel writes
    ./kfeed.py --selftest             # verify ioctl number + struct packing

Real use (root)
    sudo ./kfeed.py                   # feed continuously; shows entropy_avail
    sudo ./kfeed.py --credit-bits 4   # credit 4 bits per output byte (cautious)
"""

import argparse
import struct
import sys

from libinfnoise import InfiniteNoise, __version__, __build__, __author__

_EPILOG = "Author: %s\nlibinfnoise %s (build %s)  -  MIT License" % (__author__, __version__, __build__)

# struct rand_pool_info { int entropy_count; int buf_size; __u32 buf[]; }
# RNDADDENTROPY = _IOW('R', 0x03, int[2])  ->  0x40085203 on Linux.
RNDADDENTROPY = 0x40085203
ENTROPY_AVAIL = "/proc/sys/kernel/random/entropy_avail"
POOL_SIZE = "/proc/sys/kernel/random/poolsize"


def make_payload(data, entropy_bits):
    """Build the rand_pool_info struct: entropy_count, buf_size, buf."""
    return struct.pack("ii", int(entropy_bits), len(data)) + bytes(data)


def read_proc_int(path):
    try:
        with open(path) as f:
            return int(f.read().strip())
    except OSError:
        return None


def selftest():
    # ioctl number check
    def _iow(t, nr, size):
        return (1 << 30) | (size << 16) | (ord(t) << 8) | nr
    n = _iow("R", 0x03, struct.calcsize("ii"))
    ok1 = (n == RNDADDENTROPY)
    print("%-40s %s (0x%08x)" % ("RNDADDENTROPY ioctl number", "OK" if ok1 else "FAIL", n))
    # struct packing check
    pay = make_payload(b"\xaa\xbb\xcc\xdd", 32)
    ok2 = (pay == struct.pack("ii", 32, 4) + b"\xaa\xbb\xcc\xdd")
    print("%-40s %s" % ("rand_pool_info packing", "OK" if ok2 else "FAIL"))
    ok3 = (len(make_payload(b"x" * 64, 8)) == 8 + 64)
    print("%-40s %s" % ("payload size = 8 + buf_size", "OK" if ok3 else "FAIL"))
    return 0 if (ok1 and ok2 and ok3) else 1


def main(argv=None):
    p = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__, epilog=_EPILOG)
    p.add_argument("--version", action="version",
                   version="kfeed (libinfnoise %s build %s)" % (__version__, __build__))
    p.add_argument("-n", "--bytes", type=int, default=None,
                   help="total bytes to feed then stop (default: forever)")
    p.add_argument("--chunk", type=int, default=64,
                   help="bytes per ioctl submission (default: 64)")
    p.add_argument("--credit-bits", type=int, default=8,
                   help="entropy bits credited per output byte (default: 8; "
                        "lower is more conservative)")
    p.add_argument("--multiplier", type=int, default=2,
                   help="TRNG output multiplier (default: 2)")
    p.add_argument("--serial", help="select device by serial number")
    p.add_argument("--dry-run", action="store_true",
                   help="don't open the kernel device; print payloads only")
    p.add_argument("--selftest", action="store_true",
                   help="verify ioctl number + struct packing, then exit")
    p.add_argument("--quiet", action="store_true", help="suppress status lines")
    args = p.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.credit_bits < 0 or args.credit_bits > 8:
        p.error("--credit-bits must be 0..8")

    fd = None
    if not args.dry_run:
        import fcntl
        try:
            fd = open("/dev/random", "wb", buffering=0)
        except PermissionError:
            sys.stderr.write("kfeed: need root to open /dev/random for writing\n")
            return 1

        if not args.quiet:
            sys.stderr.write("poolsize=%s  entropy_avail(before)=%s\n" % (
                read_proc_int(POOL_SIZE), read_proc_int(ENTROPY_AVAIL)))

    fed = 0
    try:
        with InfiniteNoise(serial=args.serial, whiten=True) as trng:
            while args.bytes is None or fed < args.bytes:
                want = args.chunk
                if args.bytes is not None:
                    want = min(want, args.bytes - fed)
                data = trng.read(want, multiplier=args.multiplier)
                credit = len(data) * args.credit_bits
                payload = make_payload(data, credit)
                if args.dry_run:
                    print("ioctl RNDADDENTROPY: entropy_count=%d bits, "
                          "buf_size=%d, buf=%s%s" % (
                              credit, len(data), data[:8].hex(),
                              "..." if len(data) > 8 else ""))
                else:
                    import fcntl
                    fcntl.ioctl(fd, RNDADDENTROPY, payload)
                fed += len(data)
                if not args.quiet and not args.dry_run and (fed % 4096 < args.chunk):
                    sys.stderr.write("fed=%d bytes  entropy_avail=%s\r" % (
                        fed, read_proc_int(ENTROPY_AVAIL)))
                    sys.stderr.flush()
    except KeyboardInterrupt:
        pass
    except OSError as e:
        sys.stderr.write("\nkfeed: %s\n" % e)
        return 1
    finally:
        if fd is not None:
            if not args.quiet:
                sys.stderr.write("\nentropy_avail(after)=%s  fed=%d bytes\n" % (
                    read_proc_int(ENTROPY_AVAIL), fed))
            fd.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
