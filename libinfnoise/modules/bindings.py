# Author: Benjamin Fries (https://github.com/unixdruid)
# SPDX-License-Identifier: MIT
"""bindings.py - minimal ctypes bindings to the system libftdi1 library.

This is the only place that touches native code. It loads libftdi1.so via
ctypes. The same shared object is what the upstream `infnoise` binary
links against.

Exposes:
    Ftdi          - thin wrapper around an ftdi_context with the few calls the
                    Infinite Noise driver needs (open, baudrate, bitmode, R/W).
    list_devices  - enumerate connected Infinite Noise TRNGs.
"""

import ctypes
import ctypes.util

INFNOISE_VENDOR_ID = 0x0403
INFNOISE_PRODUCT_ID = 0x6015


class _FtdiDeviceList(ctypes.Structure):
    pass


_FtdiDeviceList._fields_ = [
    ("next", ctypes.POINTER(_FtdiDeviceList)),
    ("dev", ctypes.c_void_p),
]


def _load_libftdi():
    candidates = ("ftdi1", "libftdi1.so.2", "libftdi1.so", "ftdi")
    for name in candidates:
        path = ctypes.util.find_library(name) or name
        try:
            return ctypes.CDLL(path)
        except OSError:
            continue
    raise OSError("libftdi1 shared library not found "
                  "(install it, e.g. 'apt install libftdi1-2' / "
                  "'dnf install libftdi' / 'pacman -S libftdi').")


_lib = None


def lib():
    """Return the (lazily loaded, signature-configured) libftdi1 handle."""
    global _lib
    if _lib is not None:
        return _lib
    L = _load_libftdi()
    c, v, ub = ctypes.c_void_p, ctypes.c_int, ctypes.c_ubyte
    P = ctypes.POINTER
    L.ftdi_new.restype = c
    L.ftdi_free.argtypes = [c]
    L.ftdi_usb_open.argtypes = [c, v, v]
    L.ftdi_usb_open.restype = v
    L.ftdi_usb_open_desc.argtypes = [c, v, v, ctypes.c_char_p, ctypes.c_char_p]
    L.ftdi_usb_open_desc.restype = v
    L.ftdi_usb_close.argtypes = [c]
    L.ftdi_usb_close.restype = v
    L.ftdi_set_baudrate.argtypes = [c, v]
    L.ftdi_set_baudrate.restype = v
    L.ftdi_set_bitmode.argtypes = [c, ub, ub]
    L.ftdi_set_bitmode.restype = v
    L.ftdi_write_data.argtypes = [c, P(ub), v]
    L.ftdi_write_data.restype = v
    L.ftdi_read_data.argtypes = [c, P(ub), v]
    L.ftdi_read_data.restype = v
    L.ftdi_get_error_string.argtypes = [c]
    L.ftdi_get_error_string.restype = ctypes.c_char_p
    L.ftdi_usb_find_all.argtypes = [c, P(P(_FtdiDeviceList)), v, v]
    L.ftdi_usb_find_all.restype = v
    L.ftdi_list_free.argtypes = [P(P(_FtdiDeviceList))]
    L.ftdi_usb_get_strings.argtypes = [
        c, ctypes.c_void_p,
        ctypes.c_char_p, v, ctypes.c_char_p, v, ctypes.c_char_p, v]
    L.ftdi_usb_get_strings.restype = v
    _lib = L
    return L


class Ftdi:
    """A single ftdi_context with the operations the INM driver requires."""

    def __init__(self):
        self.L = lib()
        self.ctx = self.L.ftdi_new()
        if not self.ctx:
            raise OSError("ftdi_new failed")

    def error_string(self):
        return self.L.ftdi_get_error_string(self.ctx).decode(errors="replace")

    def open(self, vid, pid, serial=None):
        if serial is None:
            return self.L.ftdi_usb_open(self.ctx, vid, pid)
        return self.L.ftdi_usb_open_desc(self.ctx, vid, pid, None,
                                         serial.encode())

    def set_baudrate(self, baud):
        return self.L.ftdi_set_baudrate(self.ctx, baud)

    def set_bitmode(self, mask, mode):
        return self.L.ftdi_set_bitmode(self.ctx, mask, mode)

    def write(self, buf, length):
        return self.L.ftdi_write_data(self.ctx, buf, length)

    def read_into(self, buf, offset, length):
        """Read up to `length` bytes into ctypes buffer `buf` at `offset`."""
        ptr = ctypes.cast(ctypes.addressof(buf) + offset,
                          ctypes.POINTER(ctypes.c_ubyte))
        return self.L.ftdi_read_data(self.ctx, ptr, length)

    def close(self):
        if getattr(self, "ctx", None):
            try:
                self.L.ftdi_usb_close(self.ctx)
            finally:
                self.L.ftdi_free(self.ctx)
                self.ctx = None


def list_devices():
    """Return [{manufacturer, description, serial}, ...] for each TRNG found."""
    L = lib()
    ctx = L.ftdi_new()
    if not ctx:
        raise OSError("ftdi_new failed")
    try:
        devlist = ctypes.POINTER(_FtdiDeviceList)()
        rc = L.ftdi_usb_find_all(ctx, ctypes.byref(devlist),
                                 INFNOISE_VENDOR_ID, INFNOISE_PRODUCT_ID)
        if rc < 0:
            raise OSError(L.ftdi_get_error_string(ctx).decode(errors="replace"))
        out = []
        node = devlist
        while node:
            mnf = ctypes.create_string_buffer(128)
            desc = ctypes.create_string_buffer(128)
            ser = ctypes.create_string_buffer(128)
            grc = L.ftdi_usb_get_strings(ctx, node.contents.dev,
                                         mnf, 128, desc, 128, ser, 128)
            if grc < 0:
                raise OSError(L.ftdi_get_error_string(ctx).decode(errors="replace"))
            out.append({
                "manufacturer": mnf.value.decode(errors="replace"),
                "description": desc.value.decode(errors="replace"),
                "serial": ser.value.decode(errors="replace"),
            })
            node = node.contents.next
        if devlist:
            L.ftdi_list_free(ctypes.byref(devlist))
        return out
    finally:
        L.ftdi_free(ctx)
