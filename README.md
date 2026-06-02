# infnoise_python

**Version 1.0** (build 202606022124)

A Python driver and toolkit for the [Infinite Noise](https://github.com/leetronics/infnoise)
hardware true random number generator (the FTDI FT240X based USB key).

It drives the chip directly through `ctypes` against the system `libftdi1`
library — there is no `infnoise` binary involved and no third‑party Python
package to install. The driver is a port of the upstream C driver
(`libinfnoise.c` + `healthcheck.c` + Keccak‑F[1600]) and has been verified to
match the compiled C **bit‑for‑bit** (see [Correctness](#correctness)).

## Requirements

- Python 3.7+
- `libftdi1` (system shared library) — `apt install libftdi1-2`,
  `dnf install libftdi`, `pacman -S libftdi`, etc.
- An Infinite Noise TRNG plugged in.

No `pip install` is needed.

## Device access

Only one process can open the TRNG at a time, and the process needs USB access.

Install the included udev rule (grants `dialout` access, no root needed, and
does **not** start any daemon that would grab the device):
```sh
sudo cp extras/75-infnoise.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG dialout "$USER"   # then re-login, and re-plug the device
```
- If the `infnoise.service` systemd unit is running, it holds the device. Stop
  it (and disable autostart if you want exclusive use):
  ```sh
  sudo systemctl stop infnoise.service
  sudo systemctl disable infnoise.service
  ```

List connected devices and their serials:
```sh
./keygen.py --list-devices
```

## Apps

### `keygen.py` — generate keys / random bytes
```sh
./keygen.py                       # 32 bytes (256-bit), hex
./keygen.py -n 16 -f base64       # 128-bit key, base64
./keygen.py -n 20 -f base32       # base32 (e.g. for TOTP secrets)
./keygen.py -n 32 -c 5            # five 256-bit keys
./keygen.py -n 64 -f raw -o key.bin
```
Options: `-n/--bytes`, `-c/--count`, `-f/--format`
(`hex` `HEX` `base64` `base64url` `base32` `bits` `raw`), `-o/--output`,
`--raw`, `--multiplier`, `--serial`, `--debug`, `--list-devices`, `--version`.

### `feed.py` — stream bytes for piping
```sh
./feed.py | pv > /dev/null        # stream forever, pipe anywhere
./feed.py -n 1M > random.bin      # capture exactly 1 MiB (suffixes K/M/G/T)
./feed.py | base64                # endless base64
./feed.py -n 16M --exec sha256sum # spawn a command, feed its stdin
```
Options: `-n/--bytes`, `--multiplier`, `--raw`, `--serial`, `--chunk`,
`--debug`, `--exec CMD…`.

### `health.py` — entropy health / sanity check
```sh
./health.py                       # sample, print a verdict
./health.py --watch               # live monitor
./health.py --bits 2M             # sample exactly 2,000,000 bits
./health.py --json                # machine-readable snapshot
```
Reports measured entropy per bit, estimated gain *K*, bit balance and misfire
rates. Emits no random data.

### `kfeed.py` — feed entropy to the kernel pool
```sh
./kfeed.py --selftest             # verify ioctl number + struct packing
./kfeed.py --dry-run -n 256       # print the ioctl payloads (no kernel writes)
sudo ./kfeed.py                   # feed continuously (needs root)
```
Submits whitened bytes via the `RNDADDENTROPY` ioctl on `/dev/random`.

## Library usage

The apps import a single class:

```python
from libinfnoise import InfiniteNoise

with InfiniteNoise() as trng:
    key  = trng.read(32)                 # 32 whitened bytes (key material)
    blk  = trng.read(1024, multiplier=20)
    raw  = trng.read(64, raw=True)       # raw bitstream (analysis only)
    for chunk in trng.stream(multiplier=30):
        ...                              # endless stream of blocks
    print(trng.health_stats())

for dev in InfiniteNoise.list_devices():
    print(dev["serial"])
```

## Project layout

```
keygen.py  feed.py  health.py  kfeed.py     apps
libinfnoise/
├── __init__.py                            exposes InfiniteNoise, list_devices
├── libinfnoise.py                         the InfiniteNoise facade
└── modules/
    ├── keccak.py                          Keccak-F[1600] whitening sponge
    ├── healthcheck.py                     entropy health checker
    ├── bindings.py                        ctypes bindings to libftdi1
    └── driver.py                          FT240X driver
extras/
└── 75-infnoise.rules                      udev rule for non-root device access
```

Apps depend only on `from libinfnoise import InfiniteNoise`; the `modules`
package is the engine.

## Output: whitened vs raw

By default output is **whitened** — conditioned through a Keccak sponge — and is
suitable for key material. `--multiplier` controls how many bits are squeezed
per 512 raw bits (`0` = only as many bytes as measured entropy; higher = more
throughput). `--raw` emits the unwhitened bitstream, which is biased and must
**not** be used directly as a key — it is for analysis only.

## Correctness

The math was validated against the **compiled** upstream C (`libinfnoise.a`) via
a cross‑check harness that runs identical inputs through both and compares the
output byte‑for‑byte:

- Keccak‑F[1600]: matches the canonical round constants, rho offsets and the
  all‑zero‑state permutation test vector, plus absorb/extract.
- Bit extraction, the entropy health checker (every round over 512k bits) and
  the whitening/multiplier path (`processBytes`): all identical to C.

## Throughput

Measured on the reference device (pure‑Python conditioning):

| mode | throughput |
|------|-----------|
| whitened, multiplier 10 | ~89 KiB/s |
| whitened, multiplier 30 | ~162 KiB/s |
| whitened, multiplier 100 | ~230 KiB/s |
| raw | ~37 KiB/s |

Warmup (open + health‑checker initialization over 80k bits): ~0.6 s.

## License

MIT — see [LICENSE](LICENSE). The upstream Infinite Noise driver and the Keccak
reference are CC0 (public domain), so this port is free to be MIT‑licensed.

## Credits

Python reimplementation by **Benjamin Fries**
([@unixdruid](https://github.com/unixdruid)).

Hardware and the original C driver by the Infinite Noise project (waywardgeek /
13‑37.org / leetronics). See the upstream repository for hardware design files
and the reference implementation.
