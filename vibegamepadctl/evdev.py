"""Dependency-free Linux evdev access.

Everything here is plain ``/dev/input/event*`` I/O: ioctl for device metadata and
capabilities, ``struct`` for the event stream. No kernel headers, no python-evdev.
"""

from __future__ import annotations

import errno
import fcntl
import os
import struct
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------- ioctl

_IOC_NRBITS = 8
_IOC_TYPEBITS = 8
_IOC_SIZEBITS = 14
_IOC_DIRBITS = 2

_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = 8
_IOC_SIZESHIFT = 16
_IOC_DIRSHIFT = 30

_IOC_NONE = 0
_IOC_WRITE = 1
_IOC_READ = 2

_EVDEV_TYPE = ord("E")


def _IOC(direction: int, type_: int, nr: int, size: int) -> int:
    return (
        (direction << _IOC_DIRSHIFT)
        | (type_ << _IOC_TYPESHIFT)
        | (nr << _IOC_NRSHIFT)
        | (size << _IOC_SIZESHIFT)
    )


def _IOR(type_: int, nr: int, size: int) -> int:
    return _IOC(_IOC_READ, type_, nr, size)


def _IOW(type_: int, nr: int, size: int) -> int:
    return _IOC(_IOC_WRITE, type_, nr, size)


def EVIOCGNAME(length: int) -> int:
    return _IOC(_IOC_READ, _EVDEV_TYPE, 0x06, length)


def EVIOCGPHYS(length: int) -> int:
    return _IOC(_IOC_READ, _EVDEV_TYPE, 0x07, length)


def EVIOCGUNIQ(length: int) -> int:
    return _IOC(_IOC_READ, _EVDEV_TYPE, 0x08, length)


def EVIOCGID() -> int:
    return _IOR(_EVDEV_TYPE, 0x02, 8)


def EVIOCGBIT(ev_type: int, length: int) -> int:
    return _IOC(_IOC_READ, _EVDEV_TYPE, 0x20 + ev_type, length)


def EVIOCGABS(abs_code: int) -> int:
    return _IOR(_EVDEV_TYPE, 0x40 + abs_code, 24)


def EVIOCGKEY(length: int) -> int:
    return _IOC(_IOC_READ, _EVDEV_TYPE, 0x18, length)


def EVIOCGRAB() -> int:
    return _IOW(_EVDEV_TYPE, 0x90, 4)


# ---------------------------------------------------------------------- event types

EV_SYN = 0x00
EV_KEY = 0x01
EV_REL = 0x02
EV_ABS = 0x03
EV_MSC = 0x04
EV_SW = 0x05
EV_LED = 0x11
EV_SND = 0x12
EV_REP = 0x14
EV_FF = 0x15
EV_PWR = 0x16
EV_FF_STATUS = 0x17

EV_TYPE_NAMES: Dict[int, str] = {
    EV_SYN: "EV_SYN",
    EV_KEY: "EV_KEY",
    EV_REL: "EV_REL",
    EV_ABS: "EV_ABS",
    EV_MSC: "EV_MSC",
    EV_SW: "EV_SW",
    EV_LED: "EV_LED",
    EV_SND: "EV_SND",
    EV_REP: "EV_REP",
    EV_FF: "EV_FF",
    EV_PWR: "EV_PWR",
    EV_FF_STATUS: "EV_FF_STATUS",
}

# Size in bytes used when reading each event type's capability bitmap. This is the
# kernel's advertised code space per type; which codes are actually present is
# decided by the bitmap the device reports, never by a list in this file.
CAP_BITMAP_BYTES: Dict[int, int] = {
    EV_KEY: 0x300 // 8 + 1,
    EV_REL: 0x10 // 8,
    EV_ABS: 0x40 // 8,
    EV_MSC: 0x08 // 8,
    EV_SW: 0x10 // 8,
    EV_LED: 0x10 // 8,
    EV_SND: 0x08 // 8,
    EV_FF: 0x80 // 8,
    EV_FF_STATUS: 0x80 // 8,
}

SYN_REPORT = 0x00
SYN_CONFIG = 0x01
SYN_MT_REPORT = 0x02
SYN_DROPPED = 0x03

# --------------------------------------------------------------------- code names

KEY_CODE_NAMES: Dict[int, str] = {
    0x100: "BTN_0",
    0x101: "BTN_1",
    0x102: "BTN_2",
    0x103: "BTN_3",
    0x104: "BTN_4",
    0x105: "BTN_5",
    0x106: "BTN_6",
    0x107: "BTN_7",
    0x108: "BTN_8",
    0x109: "BTN_9",
    0x110: "BTN_LEFT",
    0x111: "BTN_RIGHT",
    0x112: "BTN_MIDDLE",
    0x113: "BTN_SIDE",
    0x114: "BTN_EXTRA",
    0x115: "BTN_FORWARD",
    0x116: "BTN_BACK",
    0x117: "BTN_TASK",
    0x120: "BTN_TRIGGER",
    0x121: "BTN_THUMB",
    0x122: "BTN_THUMB2",
    0x123: "BTN_TOP",
    0x124: "BTN_TOP2",
    0x125: "BTN_PINKIE",
    0x126: "BTN_BASE",
    0x127: "BTN_BASE2",
    0x128: "BTN_BASE3",
    0x129: "BTN_BASE4",
    0x12A: "BTN_BASE5",
    0x12B: "BTN_BASE6",
    0x12F: "BTN_DEAD",
    0x130: "BTN_SOUTH",
    0x131: "BTN_EAST",
    0x132: "BTN_C",
    0x133: "BTN_NORTH",
    0x134: "BTN_WEST",
    0x135: "BTN_Z",
    0x136: "BTN_TL",
    0x137: "BTN_TR",
    0x138: "BTN_TL2",
    0x139: "BTN_TR2",
    0x13A: "BTN_SELECT",
    0x13B: "BTN_START",
    0x13C: "BTN_MODE",
    0x13D: "BTN_THUMBL",
    0x13E: "BTN_THUMBR",
    0x140: "BTN_TOOL_PEN",
    0x141: "BTN_TOOL_RUBBER",
    0x142: "BTN_TOOL_BRUSH",
    0x143: "BTN_TOOL_PENCIL",
    0x144: "BTN_TOOL_AIRBRUSH",
    0x145: "BTN_TOOL_FINGER",
    0x146: "BTN_TOOL_MOUSE",
    0x147: "BTN_TOOL_LENS",
    0x14A: "BTN_TOUCH",
    0x14B: "BTN_STYLUS",
    0x14C: "BTN_STYLUS2",
    0x14D: "BTN_TOOL_DOUBLETAP",
    0x14E: "BTN_TOOL_TRIPLETAP",
    0x14F: "BTN_TOOL_QUADTAP",
    0x150: "BTN_GEAR_DOWN",
    0x151: "BTN_GEAR_UP",
    0x160: "BTN_DPAD_UP",
    0x161: "BTN_DPAD_DOWN",
    0x162: "BTN_DPAD_LEFT",
    0x163: "BTN_DPAD_RIGHT",
}

# The kernel gives some physical controls two names; show both so a device that
# reports BTN_A is recognisable as BTN_SOUTH and vice versa.
KEY_CODE_ALIASES: Dict[int, Tuple[str, ...]] = {
    0x120: ("BTN_JOYSTICK",),
    0x130: ("BTN_A", "BTN_GAMEPAD"),
    0x131: ("BTN_B",),
    0x133: ("BTN_X",),
    0x134: ("BTN_Y",),
}

ABS_CODE_NAMES: Dict[int, str] = {
    0x00: "ABS_X",
    0x01: "ABS_Y",
    0x02: "ABS_Z",
    0x03: "ABS_RX",
    0x04: "ABS_RY",
    0x05: "ABS_RZ",
    0x06: "ABS_THROTTLE",
    0x07: "ABS_RUDDER",
    0x08: "ABS_WHEEL",
    0x09: "ABS_GAS",
    0x0A: "ABS_BRAKE",
    0x10: "ABS_HAT0X",
    0x11: "ABS_HAT0Y",
    0x12: "ABS_HAT1X",
    0x13: "ABS_HAT1Y",
    0x14: "ABS_HAT2X",
    0x15: "ABS_HAT2Y",
    0x16: "ABS_HAT3X",
    0x17: "ABS_HAT3Y",
    0x18: "ABS_PRESSURE",
    0x19: "ABS_DISTANCE",
    0x1A: "ABS_TILT_X",
    0x1B: "ABS_TILT_Y",
    0x1C: "ABS_TOOL_WIDTH",
    0x20: "ABS_VOLUME",
    0x21: "ABS_PROFILE",
    0x28: "ABS_MISC",
    0x2F: "ABS_MT_SLOT",
    0x30: "ABS_MT_TOUCH_MAJOR",
    0x31: "ABS_MT_TOUCH_MINOR",
    0x32: "ABS_MT_WIDTH_MAJOR",
    0x33: "ABS_MT_WIDTH_MINOR",
    0x34: "ABS_MT_ORIENTATION",
    0x35: "ABS_MT_POSITION_X",
    0x36: "ABS_MT_POSITION_Y",
    0x37: "ABS_MT_TOOL_TYPE",
    0x38: "ABS_MT_BLOB_ID",
    0x39: "ABS_MT_TRACKING_ID",
    0x3A: "ABS_MT_PRESSURE",
    0x3B: "ABS_MT_DISTANCE",
    0x3C: "ABS_MT_TOOL_X",
    0x3D: "ABS_MT_TOOL_Y",
}

REL_CODE_NAMES: Dict[int, str] = {
    0x00: "REL_X",
    0x01: "REL_Y",
    0x02: "REL_Z",
    0x03: "REL_RX",
    0x04: "REL_RY",
    0x05: "REL_RZ",
    0x06: "REL_HWHEEL",
    0x07: "REL_DIAL",
    0x08: "REL_WHEEL",
    0x09: "REL_MISC",
    0x0A: "REL_RESERVED",
    0x0B: "REL_WHEEL_HI_RES",
    0x0C: "REL_HWHEEL_HI_RES",
}

MSC_CODE_NAMES: Dict[int, str] = {
    0x00: "MSC_SERIAL",
    0x01: "MSC_PULSELED",
    0x02: "MSC_GESTURE",
    0x03: "MSC_RAW",
    0x04: "MSC_SCAN",
    0x05: "MSC_TIMESTAMP",
}

SW_CODE_NAMES: Dict[int, str] = {
    0x00: "SW_LID",
    0x01: "SW_TABLET_MODE",
    0x02: "SW_HEADPHONE_INSERT",
    0x03: "SW_RFKILL_ALL",
    0x04: "SW_MICROPHONE_INSERT",
    0x05: "SW_DOCK",
    0x06: "SW_LINEOUT_INSERT",
    0x07: "SW_JACK_PHYSICAL_INSERT",
    0x08: "SW_VIDEOOUT_INSERT",
    0x09: "SW_CAMERA_LENS_COVER",
    0x0A: "SW_KEYPAD_SLIDE",
    0x0B: "SW_FRONT_PROXIMITY",
    0x0C: "SW_ROTATE_LOCK",
    0x0D: "SW_LINEIN_INSERT",
    0x0E: "SW_MUTE_DEVICE",
    0x0F: "SW_PEN_INSERTED",
    0x10: "SW_MACHINE_COVER",
}

SYN_CODE_NAMES: Dict[int, str] = {
    SYN_REPORT: "SYN_REPORT",
    SYN_CONFIG: "SYN_CONFIG",
    SYN_MT_REPORT: "SYN_MT_REPORT",
    SYN_DROPPED: "SYN_DROPPED",
}

FF_CODE_NAMES: Dict[int, str] = {
    0x50: "FF_RUMBLE",
    0x51: "FF_PERIODIC",
    0x52: "FF_CONSTANT",
    0x53: "FF_SPRING",
    0x54: "FF_FRICTION",
    0x55: "FF_DAMPER",
    0x56: "FF_INERTIA",
    0x57: "FF_RAMP",
    0x58: "FF_SQUARE",
    0x59: "FF_TRIANGLE",
    0x5A: "FF_SINE",
    0x5B: "FF_SAW_UP",
    0x5C: "FF_SAW_DOWN",
    0x5D: "FF_CUSTOM",
    0x60: "FF_GAIN",
    0x61: "FF_AUTOCENTER",
}

CODE_NAMES: Dict[int, Dict[int, str]] = {
    EV_KEY: KEY_CODE_NAMES,
    EV_ABS: ABS_CODE_NAMES,
    EV_REL: REL_CODE_NAMES,
    EV_MSC: MSC_CODE_NAMES,
    EV_SW: SW_CODE_NAMES,
    EV_SYN: SYN_CODE_NAMES,
    EV_FF: FF_CODE_NAMES,
}

_CODE_PREFIX = {
    EV_KEY: "KEY_",
    EV_ABS: "ABS_",
    EV_REL: "REL_",
    EV_MSC: "MSC_",
    EV_SW: "SW_",
    EV_SYN: "SYN_",
    EV_FF: "FF_",
}

BUSTYPE_NAMES: Dict[int, str] = {
    0x01: "PCI",
    0x02: "ISAPNP",
    0x03: "USB",
    0x04: "HIL",
    0x05: "Bluetooth",
    0x06: "Virtual",
    0x10: "ISA",
    0x11: "i8042",
    0x12: "XTKBD",
    0x13: "RS232",
    0x14: "GAMEPORT",
    0x15: "PARPORT",
    0x16: "AMIGA",
    0x17: "ADB",
    0x18: "I2C",
    0x19: "HOST",
    0x1A: "GSC",
    0x1B: "ATARI",
    0x1C: "SPI",
    0x1D: "RMI",
    0x1E: "CEC",
    0x1F: "INTEL_ISHTP",
    0x20: "AMD_SFH",
}


def ev_type_name(ev_type: int) -> str:
    return EV_TYPE_NAMES.get(ev_type, "EV_0x%02x" % ev_type)


def code_name(ev_type: int, code: int) -> str:
    """Human name for a code. Unknown codes still get a stable, printable name."""
    table = CODE_NAMES.get(ev_type)
    if table and code in table:
        return table[code]
    prefix = _CODE_PREFIX.get(ev_type, "CODE_")
    return "%s0x%03x" % (prefix, code)


def code_label(ev_type: int, code: int) -> str:
    """Name with kernel aliases, e.g. ``BTN_SOUTH (BTN_A)``."""
    name = code_name(ev_type, code)
    aliases = KEY_CODE_ALIASES.get(code) if ev_type == EV_KEY else None
    if aliases:
        return "%s (%s)" % (name, ", ".join(aliases))
    return name


def resolve_code(ev_type: int, spec: str) -> int:
    """Turn ``BTN_SOUTH``, ``0x130`` or ``304`` into a code number."""
    table = CODE_NAMES.get(ev_type, {})
    for code, name in table.items():
        if spec.upper() == name:
            return code
    for code, aliases in KEY_CODE_ALIASES.items():
        if ev_type == EV_KEY and any(spec.upper() == a for a in aliases):
            return code
    return int(spec, 0)


def resolve_code_any(spec: str) -> int:
    """Resolve a code name from any event type, so ``--code ABS_X`` just works."""
    wanted = spec.upper()
    for table in CODE_NAMES.values():
        for code, name in table.items():
            if wanted == name:
                return code
    for code, aliases in KEY_CODE_ALIASES.items():
        if any(wanted == alias for alias in aliases):
            return code
    return int(spec, 0)


def resolve_ev_type(spec: str) -> int:
    wanted = spec.upper()
    if not wanted.startswith("EV_"):
        wanted = "EV_" + wanted
    for number, name in EV_TYPE_NAMES.items():
        if wanted == name:
            return number
    return int(spec, 0)


# ------------------------------------------------------------------- struct decoding

# Native layout: struct timeval + __u16 + __u16 + __s32. '@' picks the platform's
# native long/alignment, giving 24 bytes on 64-bit and 16 bytes on 32-bit Linux.
EVENT_STRUCT = struct.Struct("@llHHi")
EVENT_SIZE = EVENT_STRUCT.size

ABSINFO_STRUCT = struct.Struct("=iiiiii")

BITS_PER_LONG = struct.calcsize("l") * 8


class InputEvent:
    """One raw ``struct input_event``."""

    __slots__ = ("sec", "usec", "type", "code", "value")

    def __init__(self, sec: int, usec: int, type_: int, code: int, value: int) -> None:  # noqa: A002
        self.sec = sec
        self.usec = usec
        self.type = type_
        self.code = code
        self.value = value

    @property
    def timestamp(self) -> float:
        return self.sec + self.usec / 1_000_000.0

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "<InputEvent %s %s=%d t=%.6f>" % (
            ev_type_name(self.type),
            code_name(self.type, self.code),
            self.value,
            self.timestamp,
        )


def parse_events(buffer: bytes) -> Tuple[List[InputEvent], bytes]:
    """Decode as many events as ``buffer`` holds; return them and the leftover."""
    count = len(buffer) // EVENT_SIZE
    events = [
        InputEvent(*EVENT_STRUCT.unpack_from(buffer, i * EVENT_SIZE))
        for i in range(count)
    ]
    return events, buffer[count * EVENT_SIZE :]


def decode_bitmap(data: bytes) -> List[int]:
    """Codes whose bit is set in an EVIOCGBIT-style bitmap (LSB = code 0)."""
    codes: List[int] = []
    for byte_index, byte in enumerate(data):
        for bit in range(8):
            if byte & (1 << bit):
                codes.append(byte_index * 8 + bit)
    return codes


def parse_sysfs_bitmap(text: str) -> List[int]:
    """Decode the hex bitmap sysfs prints under ``capabilities/``.

    Words are printed most-significant first, each a machine word wide.
    """
    words = text.split()
    codes: List[int] = []
    total = len(words)
    for position, word in enumerate(words):
        value = int(word, 16)
        base = (total - 1 - position) * BITS_PER_LONG
        for bit in range(BITS_PER_LONG):
            if value & (1 << bit):
                codes.append(base + bit)
    return sorted(codes)


class AbsInfo:
    """``struct input_absinfo``: range and filtering hints for one axis."""

    __slots__ = ("code", "value", "minimum", "maximum", "fuzz", "flat", "resolution")

    def __init__(self, code: int, value: int, minimum: int, maximum: int,
                 fuzz: int, flat: int, resolution: int) -> None:
        self.code = code
        self.value = value
        self.minimum = minimum
        self.maximum = maximum
        self.fuzz = fuzz
        self.flat = flat
        self.resolution = resolution

    @property
    def span(self) -> int:
        return self.maximum - self.minimum

    def normalize(self, value: Optional[int] = None) -> float:
        """Map a raw value to a float: -1..1 when the axis is centred, else 0..1."""
        if value is None:
            value = self.value
        if self.span <= 0:
            return 0.0
        mid = (self.minimum + self.maximum) / 2.0
        half = self.span / 2.0
        if self.minimum < 0 < self.maximum:
            return round((value - mid) / half, 4)
        return round((value - self.minimum) / self.span, 4)


# -------------------------------------------------------------------------- device


class GamepadDevice:
    """An open ``/dev/input/event*`` node."""

    def __init__(self, path: str, nonblocking: bool = True) -> None:
        self.path = path
        flags = os.O_RDONLY | (os.O_NONBLOCK if nonblocking else 0)
        self.fd = os.open(path, flags)
        self._pending = b""

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def __enter__(self) -> "GamepadDevice":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- metadata ----------------------------------------------------------
    def _string_ioctl(self, request: int, length: int = 256) -> str:
        buf = bytearray(length)
        try:
            fcntl.ioctl(self.fd, request, buf, True)
        except OSError:
            return ""
        return buf.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()

    def name(self) -> str:
        return self._string_ioctl(EVIOCGNAME(256))

    def phys(self) -> str:
        return self._string_ioctl(EVIOCGPHYS(256))

    def uniq(self) -> str:
        return self._string_ioctl(EVIOCGUNIQ(256))

    def ids(self) -> Tuple[int, int, int, int]:
        """(bustype, vendor, product, version)"""
        buf = bytearray(8)
        try:
            fcntl.ioctl(self.fd, EVIOCGID(), buf, True)
        except OSError:
            return (0, 0, 0, 0)
        return struct.unpack("=HHHH", bytes(buf))

    def capabilities(self) -> Dict[int, List[int]]:
        """Event type -> sorted list of codes the device reports for it."""
        type_buf = bytearray(8)
        try:
            fcntl.ioctl(self.fd, EVIOCGBIT(0, len(type_buf)), type_buf, True)
        except OSError:
            return {}

        caps: Dict[int, List[int]] = {}
        for ev_type in decode_bitmap(bytes(type_buf)):
            size = CAP_BITMAP_BYTES.get(ev_type)
            if not size:
                continue
            buf = bytearray(size)
            try:
                fcntl.ioctl(self.fd, EVIOCGBIT(ev_type, size), buf, True)
            except OSError:
                continue
            codes = decode_bitmap(bytes(buf))
            if codes:
                caps[ev_type] = codes
        return caps

    def absinfo(self, code: int) -> Optional[AbsInfo]:
        buf = bytearray(ABSINFO_STRUCT.size)
        try:
            fcntl.ioctl(self.fd, EVIOCGABS(code), buf, True)
        except OSError:
            return None
        return AbsInfo(code, *ABSINFO_STRUCT.unpack(bytes(buf)))

    def key_state(self) -> List[int]:
        """Codes the device currently reports as held down (EVIOCGKEY)."""
        buf = bytearray(CAP_BITMAP_BYTES[EV_KEY])
        try:
            fcntl.ioctl(self.fd, EVIOCGKEY(len(buf)), buf, True)
        except OSError:
            return []
        return decode_bitmap(bytes(buf))

    def absinfo_all(self, codes: Iterable[int]) -> Dict[int, AbsInfo]:
        result: Dict[int, AbsInfo] = {}
        for code in codes:
            info = self.absinfo(code)
            if info is not None:
                result[code] = info
        return result

    # -- exclusive access --------------------------------------------------
    def grab(self, on: bool = True) -> None:
        fcntl.ioctl(self.fd, EVIOCGRAB(), struct.pack("=i", 1 if on else 0))

    # -- event stream ------------------------------------------------------
    @property
    def pending(self) -> bytes:
        return self._pending

    def read_events(self) -> List[InputEvent]:
        """Return currently available events ([] when nothing is pending)."""
        if self.fd < 0:
            return []
        try:
            chunk = os.read(self.fd, EVENT_SIZE * 64)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return []
            raise
        if not chunk:
            return []
        events, self._pending = parse_events(self._pending + chunk)
        return events
