"""Input device discovery: sysfs enumeration, lsusb correlation, selection.

Discovery goes through sysfs so ``list`` works without any device permissions;
``lsusb`` is used only to show the USB-level description of a device.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from . import evdev

SYSFS_INPUT = "/sys/class/input"
DEV_INPUT = "/dev/input"
DEV_INPUT_BY_ID = "/dev/input/by-id"


# ------------------------------------------------------------------------ helpers


def read_text(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return default


def read_int(path: str, default: int = 0) -> int:
    """Decimal sysfs value (busnum, devnum, ...)."""
    text = read_text(path)
    try:
        return int(text, 10)
    except (TypeError, ValueError):
        return default


def read_hex(path: str, default: int = 0) -> int:
    """Hex sysfs value without a 0x prefix (id/vendor, id/product, id/bustype)."""
    text = read_text(path)
    try:
        return int(text, 16)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------------- lsusb


@dataclass(frozen=True)
class LsusbEntry:
    bus: int
    device: int
    vendor: int
    product: int
    description: str

    @property
    def usb_id(self) -> str:
        return "%04x:%04x" % (self.vendor, self.product)


_LSUSB_LINE = re.compile(
    r"^Bus\s+(\d+)\s+Device\s+(\d+):\s+ID\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*(.*)$"
)


def lsusb_entries() -> List[LsusbEntry]:
    """USB devices reported by ``lsusb`` (empty list when it is unavailable)."""
    binary = shutil.which("lsusb")
    if not binary:
        return []
    try:
        output = subprocess.run(
            [binary], capture_output=True, text=True, timeout=5, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []

    entries: List[LsusbEntry] = []
    for line in output.splitlines():
        match = _LSUSB_LINE.match(line.strip())
        if not match:
            continue
        bus, device, vendor, product, description = match.groups()
        entries.append(
            LsusbEntry(
                bus=int(bus),
                device=int(device),
                vendor=int(vendor, 16),
                product=int(product, 16),
                description=description.strip(),
            )
        )
    return entries


def usb_ancestor(sysfs_device: str) -> Optional[str]:
    """Walk up from an input device to the USB interface directory, if any."""
    current = os.path.realpath(sysfs_device)
    while current and current != "/":
        if os.path.exists(os.path.join(current, "idVendor")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None


# ---------------------------------------------------------------------- discovery


@dataclass
class InputDevice:
    """One ``/dev/input/event*`` node as described by sysfs."""

    path: str
    sysfs: str
    name: str
    phys: str = ""
    uniq: str = ""
    bustype: int = 0
    vendor: int = 0
    product: int = 0
    version: int = 0
    ev_types: Tuple[int, ...] = ()
    key_codes: Tuple[int, ...] = ()
    abs_codes: Tuple[int, ...] = ()
    rel_codes: Tuple[int, ...] = ()
    sw_codes: Tuple[int, ...] = ()
    ff_codes: Tuple[int, ...] = ()
    msc_codes: Tuple[int, ...] = ()
    lsusb: Optional[LsusbEntry] = None
    usb_busnum: int = 0
    usb_devnum: int = 0

    @property
    def usb_id(self) -> str:
        return "%04x:%04x" % (self.vendor, self.product)

    @property
    def is_gamepad(self) -> bool:
        """Heuristic: axes plus gamepad-style buttons, hats or triggers."""
        has_xy = 0x00 in self.abs_codes and 0x01 in self.abs_codes
        has_hat = 0x10 in self.abs_codes or 0x11 in self.abs_codes
        buttons = set(self.key_codes)
        has_pad_button = any(
            (0x120 <= code <= 0x13F) or (0x160 <= code <= 0x163)
            or (0x1C0 <= code <= 0x1E7)
            for code in buttons
        )
        return has_pad_button or (has_xy and (has_hat or len(self.abs_codes) >= 2))

    @property
    def button_count(self) -> int:
        return len(self.key_codes)

    @property
    def axis_count(self) -> int:
        return len(self.abs_codes)

    def describe(self) -> str:
        if self.lsusb and self.lsusb.description:
            return self.lsusb.description
        return self.name


def _capability(event_dir: str, kind: str) -> Tuple[int, ...]:
    text = read_text(os.path.join(event_dir, "device", "capabilities", kind))
    if not text:
        return ()
    return tuple(evdev.parse_sysfs_bitmap(text))


def load_device(event_path: str, usb_lookup: Optional[Dict[Tuple[int, int, int, int], LsusbEntry]] = None) -> InputDevice:
    event_dir = os.path.join(SYSFS_INPUT, os.path.basename(event_path))
    device_dir = os.path.join(event_dir, "device")

    sysfs_real = os.path.realpath(device_dir)

    device = InputDevice(
        path=event_path,
        sysfs=sysfs_real,
        name=read_text(os.path.join(device_dir, "name")) or os.path.basename(event_path),
        phys=read_text(os.path.join(device_dir, "phys")),
        uniq=read_text(os.path.join(device_dir, "uniq")),
        bustype=read_hex(os.path.join(device_dir, "id", "bustype")),
        vendor=read_hex(os.path.join(device_dir, "id", "vendor")),
        product=read_hex(os.path.join(device_dir, "id", "product")),
        version=read_hex(os.path.join(device_dir, "id", "version")),
        ev_types=_capability(event_dir, "ev"),
        key_codes=_capability(event_dir, "key"),
        abs_codes=_capability(event_dir, "abs"),
        rel_codes=_capability(event_dir, "rel"),
        sw_codes=_capability(event_dir, "sw"),
        ff_codes=_capability(event_dir, "ff"),
        msc_codes=_capability(event_dir, "msc"),
    )

    usb_dir = usb_ancestor(sysfs_real)
    if usb_dir:
        device.usb_busnum = read_int(os.path.join(usb_dir, "busnum"))
        device.usb_devnum = read_int(os.path.join(usb_dir, "devnum"))
        vendor = read_hex(os.path.join(usb_dir, "idVendor"))
        product = read_hex(os.path.join(usb_dir, "idProduct"))
        if vendor:
            device.vendor = vendor
        if product:
            device.product = product
        if usb_lookup:
            device.lsusb = usb_lookup.get(
                (device.vendor, device.product, device.usb_busnum, device.usb_devnum)
            ) or usb_lookup.get((device.vendor, device.product, 0, 0))
    return device


def find_devices(include_non_gamepads: bool = True) -> List[InputDevice]:
    """All input event nodes, gamepads first (then USB devices, then by path)."""
    entries = lsusb_entries()
    lookup: Dict[Tuple[int, int, int, int], LsusbEntry] = {}
    by_id: Dict[Tuple[int, int], LsusbEntry] = {}
    for entry in entries:
        lookup[(entry.vendor, entry.product, entry.bus, entry.device)] = entry
        by_id.setdefault((entry.vendor, entry.product), entry)
    # Fallback for devices whose bus/device numbers we cannot resolve.
    for key, entry in by_id.items():
        lookup.setdefault((key[0], key[1], 0, 0), entry)

    paths = sorted(
        glob.glob(os.path.join(SYSFS_INPUT, "event*")),
        key=lambda p: int(re.sub(r"\D", "", os.path.basename(p)) or 0),
    )

    devices = []
    for sysfs_event in paths:
        event_path = os.path.join(DEV_INPUT, os.path.basename(sysfs_event))
        try:
            devices.append(load_device(event_path, lookup))
        except OSError:
            continue

    devices.sort(key=lambda d: (not d.is_gamepad,
                                d.bustype != 0x03,
                                int(re.sub(r"\D", "", os.path.basename(d.path)) or 0)))
    if include_non_gamepads:
        return devices
    return [d for d in devices if d.is_gamepad]


# ---------------------------------------------------------------------- selection


class DeviceSelectionError(LookupError):
    pass


def describe_choices(devices: Sequence[InputDevice]) -> str:
    lines = ["Available devices:"]
    for index, device in enumerate(devices):
        lines.append(
            "  [%d] %-22s %-38s %s  (%d buttons, %d axes)"
            % (
                index,
                device.path,
                device.name[:38],
                device.usb_id if device.vendor else "-",
                device.button_count,
                device.axis_count,
            )
        )
    return "\n".join(lines)


def select_device(
    spec: Optional[str],
    devices: Optional[Sequence[InputDevice]] = None,
    gamepads_only: bool = True,
) -> InputDevice:
    """Resolve a user-supplied device spec to a device.

    Accepted forms (checked in this order):
      ``0`` / ``#0``                     index from ``vibegamepadctl list``
      ``/dev/input/event4``              explicit path
      ``usb-...-event-joystick``         /dev/input/by-id link name
      ``0079:0006``                      USB vendor:product
      ``something in the name``          case-insensitive name substring
      ``usb-0000:00:1d.0-1.5/input0``    phys string
    """
    pool = list(devices) if devices is not None else find_devices(include_non_gamepads=True)
    candidates = [d for d in pool if d.is_gamepad] if gamepads_only else pool

    if not candidates:
        raise DeviceSelectionError(
            "No gamepad found.\n"
            "Check `vibegamepadctl list --all` to see every input device, and "
            "`vibegamepadctl list --usb` "
            "for the USB side."
        )

    if spec is None or spec == "":
        if len(candidates) == 1:
            return candidates[0]
        raise DeviceSelectionError(
            "Several gamepads are connected; pick one with -d.\n" + describe_choices(candidates)
        )

    spec = spec.strip()

    index_match = re.fullmatch(r"#?(\d+)", spec)
    if index_match:
        index = int(index_match.group(1))
        if 0 <= index < len(candidates):
            return candidates[index]
        raise DeviceSelectionError(
            "No device at index %d.\n%s" % (index, describe_choices(candidates))
        )

    usb_id = re.fullmatch(r"(?:usb:)?([0-9a-fA-F]{4}):([0-9a-fA-F]{4})", spec)
    if usb_id:
        vendor, product = int(usb_id.group(1), 16), int(usb_id.group(2), 16)
        matches = [d for d in candidates if d.vendor == vendor and d.product == product]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise DeviceSelectionError(
                "Several devices match %04x:%04x; use a path or index instead.\n%s"
                % (vendor, product, describe_choices(matches))
            )
        raise DeviceSelectionError(
            "No gamepad with USB id %04x:%04x (try `vibegamepadctl list --usb`)." % (vendor, product)
        )

    if os.path.isabs(spec) or "/" in spec:
        real = os.path.realpath(spec)
        for device in pool:
            if os.path.realpath(device.path) == real:
                return device
        if os.path.exists(spec):
            # A real node that sysfs did not describe (unusual, but usable).
            return InputDevice(path=spec, sysfs="", name=os.path.basename(spec))
        by_id_path = os.path.join(DEV_INPUT_BY_ID, spec)
        if os.path.exists(by_id_path):
            real = os.path.realpath(by_id_path)
            for device in pool:
                if os.path.realpath(device.path) == real:
                    return device
        # Fall through: a phys string also contains "/" (e.g. usb-1-5/input0),
        # so it is matched below rather than rejected as a path here.

    by_id_path = os.path.join(DEV_INPUT_BY_ID, spec)
    if os.path.exists(by_id_path):
        real = os.path.realpath(by_id_path)
        for device in pool:
            if os.path.realpath(device.path) == real:
                return device

    lowered = spec.lower()
    matches = [d for d in candidates if lowered in d.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise DeviceSelectionError(
            "Several devices match %r; use a path or index instead.\n%s"
            % (spec, describe_choices(matches))
        )

    phys_matches = [d for d in pool if lowered in (d.phys or "").lower()]
    if len(phys_matches) == 1:
        return phys_matches[0]

    raise DeviceSelectionError(
        "Cannot find device %r.\n%s" % (spec, describe_choices(candidates))
    )
