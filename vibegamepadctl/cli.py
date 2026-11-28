"""Command line interface for vibegamepadctl."""

from __future__ import annotations

import argparse
import csv
import errno
import json
import os
import select
import signal
import sys
import time
from typing import Dict, List, Optional, Sequence, Tuple

from . import __version__, devices, evdev

PROG = "vibegamepadctl"

# How often --wait looks again for a device that is not there yet.
WAIT_POLL_SECONDS = 0.5


# ------------------------------------------------------------------------- helpers


def permission_hint(path: str) -> str:
    return (
        "Permission denied opening %s\n\n"
        "Reading an input node needs permission on the node itself; it is usually\n"
        "root:input 0660. Pick one of these two options.\n\n"
        "1) Add your user to the 'input' group, then log out and back in:\n"
        "       sudo usermod -aG input \"$USER\"\n\n"
        "2) Or grant the logged-in user access through a udev rule.\n"
        "   udev has no '|' alternation in KERNEL patterns, so use one rule per\n"
        "   node pattern. In /etc/udev/rules.d/60-vibegamepadctl.rules:\n"
        "       SUBSYSTEM==\"input\", KERNEL==\"js*\", TAG+=\"uaccess\"\n"
        "       SUBSYSTEM==\"input\", KERNEL==\"event*\", TAG+=\"uaccess\"\n"
        "   then apply it:\n"
        "       sudo udevadm control --reload-rules\n"
        "       sudo udevadm trigger\n\n"
        "(`vibegamepadctl list` needs no permissions: it reads sysfs.)"
        % path
    )


def open_gamepad(device: devices.InputDevice, grab: bool = False) -> evdev.GamepadDevice:
    try:
        handle = evdev.GamepadDevice(device.path, nonblocking=True)
    except PermissionError:
        raise SystemExit(permission_hint(device.path))
    except FileNotFoundError:
        raise SystemExit("Device %s disappeared. Re-run `%s list`." % (device.path, PROG))
    if grab:
        try:
            handle.grab(True)
        except OSError as exc:
            handle.close()
            raise SystemExit("Cannot grab %s exclusively: %s" % (device.path, exc.strerror))
    return handle


def resolve(spec: Optional[str], gamepads_only: bool = True,
            wait: bool = False) -> devices.InputDevice:
    """Pick a device, or with ``wait``, block until one is there to pick."""
    spec = spec or os.environ.get("VIBEGAMEPADCTL_DEVICE") or None
    if not wait:
        try:
            return devices.select_device(spec, gamepads_only=gamepads_only)
        except devices.DeviceSelectionError as exc:
            raise SystemExit(str(exc))

    announced = None
    while True:
        try:
            return devices.select_device(spec, gamepads_only=gamepads_only)
        except devices.DeviceSelectionError as exc:
            # Only repeat the explanation when it changes; this may loop for a while.
            if str(exc) != announced:
                print(str(exc), file=sys.stderr)
                print("Waiting for a gamepad to appear (Ctrl-C to stop)...", file=sys.stderr)
                announced = str(exc)
            time.sleep(WAIT_POLL_SECONDS)


def emit_json(payload: object) -> None:
    json.dump(payload, sys.stdout, indent=2, sort_keys=False)
    sys.stdout.write("\n")
    sys.stdout.flush()


# ---------------------------------------------------------------------------- list


def _access_note(path: str) -> str:
    if os.access(path, os.R_OK):
        return ""
    return "  [no read permission]"


def cmd_list(args: argparse.Namespace) -> int:
    all_devices = devices.find_devices(include_non_gamepads=True)

    if args.usb:
        return _list_usb(all_devices, as_json=args.json)

    shown = all_devices if args.all else [d for d in all_devices if d.is_gamepad]

    if args.json:
        emit_json(
            [
                {
                    "index": index,
                    "path": d.path,
                    "name": d.name,
                    "usb_id": d.usb_id if d.vendor else None,
                    "phys": d.phys,
                    "bustype": d.bustype,
                    "bustype_name": evdev.BUSTYPE_NAMES.get(d.bustype, "0x%02x" % d.bustype),
                    "buttons": list(d.key_codes),
                    "button_names": [evdev.code_name(evdev.EV_KEY, c) for c in d.key_codes],
                    "axes": list(d.abs_codes),
                    "axis_names": [evdev.code_name(evdev.EV_ABS, c) for c in d.abs_codes],
                    "lsusb": d.lsusb.description if d.lsusb else None,
                    "is_gamepad": d.is_gamepad,
                    "readable": os.access(d.path, os.R_OK),
                }
                for index, d in enumerate(shown)
            ]
        )
        return 0

    if not shown:
        print("No gamepad input devices found.")
        print("Try `%s list --all` or `%s list --usb`." % (PROG, PROG))
        return 1

    name_column = 3 + 2 + 20 + 1 + 7 + 1 + 5 + 2 + 9 + 2
    print(
        "%3s  %-20s %7s %5s  %-9s  %s"
        % ("#", "DEVICE", "BUTTONS", "AXES", "USB ID", "NAME")
    )
    for index, device in enumerate(shown):
        print(
            "%3s  %-20s %7d %5d  %-9s  %s%s"
            % (
                index,
                device.path,
                device.button_count,
                device.axis_count,
                device.usb_id if device.vendor else "-",
                device.name,
                _access_note(device.path),
            )
        )
        if device.lsusb and device.lsusb.description:
            print("%s%s" % (" " * name_column, "lsusb: " + device.lsusb.description))

    if not args.all:
        hidden = len(all_devices) - len(shown)
        if hidden > 0:
            print("\n(%d non-gamepad input device(s) hidden; use --all to show)" % hidden)
    print("\nUse -d with an index, path, by-id name, USB id or name substring.")
    return 0


def _list_usb(all_devices: Sequence[devices.InputDevice], as_json: bool) -> int:
    entries = devices.lsusb_entries()
    if not entries:
        print("lsusb is not available (install usbutils).")
        print("Input devices known to the kernel:")
        for device in all_devices:
            print("  %-20s %s" % (device.path, device.name))
        return 1

    mapped: Dict[Tuple[int, int, int, int], List[devices.InputDevice]] = {}
    for device in all_devices:
        if device.lsusb is None:
            continue
        # Key on the USB identity rather than the object: the lsusb list is parsed
        # again here, so the entry objects are not the ones held by the devices.
        key = (device.vendor, device.product, device.usb_busnum, device.usb_devnum)
        mapped.setdefault(key, []).append(device)

    def nodes_for(entry: devices.LsusbEntry) -> List[devices.InputDevice]:
        return mapped.get((entry.vendor, entry.product, entry.bus, entry.device), [])

    if as_json:
        emit_json(
            [
                {
                    "bus": entry.bus,
                    "device": entry.device,
                    "usb_id": entry.usb_id,
                    "description": entry.description,
                    "input_nodes": [d.path for d in nodes_for(entry)],
                }
                for entry in entries
            ]
        )
        return 0

    for entry in entries:
        print(
            "Bus %03d Device %03d  ID %s  %s"
            % (entry.bus, entry.device, entry.usb_id, entry.description)
        )
        for device in nodes_for(entry):
            print(
                "    -> %-20s %s  (%d buttons, %d axes)"
                % (device.path, device.name, device.button_count, device.axis_count)
            )
    return 0


# ---------------------------------------------------------------------------- info


def cmd_info(args: argparse.Namespace) -> int:
    device = resolve(args.device)
    caps: Dict[int, List[int]] = {}
    absinfo: Dict[int, evdev.AbsInfo] = {}
    try:
        with open_gamepad(device) as handle:
            caps = handle.capabilities()
            absinfo = handle.absinfo_all(caps.get(evdev.EV_ABS, []))
    except SystemExit:
        if not os.access(device.path, os.R_OK):
            # Metadata from sysfs is still worth printing.
            caps = {
                evdev.EV_KEY: list(device.key_codes),
                evdev.EV_ABS: list(device.abs_codes),
                evdev.EV_REL: list(device.rel_codes),
                evdev.EV_SW: list(device.sw_codes),
                evdev.EV_FF: list(device.ff_codes),
            }
        else:
            raise

    buttons = caps.get(evdev.EV_KEY, list(device.key_codes))
    axes = caps.get(evdev.EV_ABS, list(device.abs_codes))
    rels = caps.get(evdev.EV_REL, list(device.rel_codes))

    if args.json:
        emit_json(
            {
                "path": device.path,
                "name": device.name,
                "phys": device.phys,
                "uniq": device.uniq,
                "usb_id": device.usb_id if device.vendor else None,
                "lsusb": device.lsusb.description if device.lsusb else None,
                "bustype": device.bustype,
                "version": "0x%04x" % device.version,
                "event_types": [
                    evdev.ev_type_name(t) for t in sorted(caps) if t != evdev.EV_SYN
                ],
                "buttons": [
                    {
                        "code": code,
                        "name": evdev.code_name(evdev.EV_KEY, code),
                        "aliases": list(evdev.KEY_CODE_ALIASES.get(code, ())),
                    }
                    for code in buttons
                ],
                "axes": [
                    {
                        "code": code,
                        "name": evdev.code_name(evdev.EV_ABS, code),
                        "min": absinfo[code].minimum if code in absinfo else None,
                        "max": absinfo[code].maximum if code in absinfo else None,
                        "fuzz": absinfo[code].fuzz if code in absinfo else None,
                        "flat": absinfo[code].flat if code in absinfo else None,
                        "resolution": absinfo[code].resolution if code in absinfo else None,
                    }
                    for code in axes
                ],
                "relative_axes": [
                    {"code": code, "name": evdev.code_name(evdev.EV_REL, code)} for code in rels
                ],
                "force_feedback": [
                    {"code": code, "name": evdev.code_name(evdev.EV_FF, code)}
                    for code in caps.get(evdev.EV_FF, [])
                ],
            }
        )
        return 0

    print("Device      %s" % device.path)
    print("Name        %s" % device.name)
    if device.lsusb and device.lsusb.description:
        print(
            "lsusb       %s (%s, bus %03d device %03d)"
            % (
                device.lsusb.description,
                device.lsusb.usb_id,
                device.lsusb.bus,
                device.lsusb.device,
            )
        )
    if device.vendor:
        print("USB id      %s" % device.usb_id)
    print(
        "Bus         %s (0x%04x)  version 0x%04x"
        % (evdev.BUSTYPE_NAMES.get(device.bustype, "unknown"), device.bustype, device.version)
    )
    if device.phys:
        print("Phys        %s" % device.phys)
    if device.uniq:
        print("Uniq        %s" % device.uniq)
    print("Sysfs       %s" % device.sysfs)
    print(
        "Event types %s"
        % " ".join(evdev.ev_type_name(t) for t in sorted(caps) if t != evdev.EV_SYN)
    )
    print("")
    print("Buttons     %d (discovered from the device, no fixed list)" % len(buttons))
    if buttons:
        width = max(len(evdev.code_label(evdev.EV_KEY, c)) for c in buttons)
        for code in buttons:
            print("  %-*s  0x%03x  value 0..1" % (width, evdev.code_label(evdev.EV_KEY, code), code))
    else:
        print("  (none reported)")

    print("")
    print("Axes        %d" % len(axes))
    if axes:
        width = max(len(evdev.code_name(evdev.EV_ABS, c)) for c in axes)
        for code in axes:
            info = absinfo.get(code)
            name = evdev.code_name(evdev.EV_ABS, code)
            if info:
                print(
                    "  %-*s  0x%03x  min=%d max=%d fuzz=%d flat=%d res=%d"
                    % (width, name, code, info.minimum, info.maximum,
                       info.fuzz, info.flat, info.resolution)
                )
            else:
                print("  %-*s  0x%03x  (range unavailable)" % (width, name, code))
    else:
        print("  (none reported)")

    if rels:
        print("")
        print("Relative    %d" % len(rels))
        for code in rels:
            print("  %-12s  0x%03x" % (evdev.code_name(evdev.EV_REL, code), code))

    ff_codes = caps.get(evdev.EV_FF, [])
    if ff_codes:
        print("")
        print("Force feedback: %s" % ", ".join(evdev.code_name(evdev.EV_FF, c) for c in ff_codes))

    if not os.access(device.path, os.R_OK):
        print("")
        print("note: no read permission on %s, so axis ranges and live values" % device.path)
        print("      are unavailable; the lists above come from sysfs.")
        print("      Run `%s monitor` once read access is granted to see raw values." % PROG)
    return 0


# ------------------------------------------------------------------------- monitor


class Monitor:
    """Formats a stream of raw events."""

    def __init__(self, args: argparse.Namespace, caps: Dict[int, List[int]],
                 absinfo: Dict[int, evdev.AbsInfo],
                 handle: Optional[evdev.GamepadDevice] = None) -> None:
        self.args = args
        self.caps = caps
        self.absinfo = absinfo
        self.handle = handle
        self.emit = getattr(self, "emit_" + args.format)
        self.axes: Dict[int, int] = {}
        self.buttons: Dict[int, int] = {}
        self.writer: Optional[csv.writer] = None
        self.csv_header_written = False
        self.dropping = False
        self.drops = 0

    # -- state -------------------------------------------------------------
    def feed(self, event: evdev.InputEvent) -> bool:
        """Track state for one event. False means it was a stale leftover."""
        if event.type == evdev.EV_SYN and event.code == evdev.SYN_DROPPED:
            # The kernel's queue overflowed, so what is still in flight belongs to
            # a frame we never saw in full. Drop the rest of it and rebuild the
            # state from the device instead of continuing from stale values.
            self.dropping = True
            self.drops += 1
            print(
                "warning: the kernel dropped events (SYN_DROPPED); discarding the "
                "rest of the frame and re-reading the device state",
                file=sys.stderr,
            )
            # Keep the event itself: captures are usually redirected to a file, so
            # the record of the drop has to travel in the stream and not on stderr.
            return True
        if self.dropping:
            if event.type != evdev.EV_SYN or event.code != evdev.SYN_REPORT:
                return False
            self.dropping = False
            self.resync()
        if event.type == evdev.EV_KEY:
            self.buttons[event.code] = event.value
        elif event.type == evdev.EV_ABS:
            self.axes[event.code] = event.value
        return True

    def resync(self) -> None:
        """Replace remembered state with what the device reports right now."""
        self.buttons.clear()
        self.axes.clear()
        if self.handle is None:  # no device to ask; empty state is all we know
            return
        for code in self.caps.get(evdev.EV_ABS, []):
            info = self.handle.absinfo(code)
            if info is not None:
                self.axes[code] = info.value
        for code in self.handle.key_state():
            self.buttons[code] = 1

    # -- filtering ---------------------------------------------------------
    def accepts(self, event: evdev.InputEvent) -> bool:
        args = self.args
        if event.type == evdev.EV_SYN and event.code == evdev.SYN_DROPPED:
            # Lost events are not a frame detail: the record of them stays in the
            # capture even when --no-syn hides the other SYNs.
            return True
        if args.no_syn and event.type == evdev.EV_SYN:
            # `state` never prints a line for a SYN; SYN_REPORT only delimits a
            # frame, so hiding SYNs must not hide the frames themselves.
            return args.format == "state"
        if args.type and event.type not in args.type:
            return False
        if args.code and event.code not in args.code:
            return False
        return True

    # -- value helpers -----------------------------------------------------
    def normalized(self, event: evdev.InputEvent) -> Optional[float]:
        if event.type != evdev.EV_ABS:
            return None
        info = self.absinfo.get(event.code)
        if info is None:
            return None
        return info.normalize(event.value)

    # -- formatters --------------------------------------------------------
    def emit_text(self, event: evdev.InputEvent) -> None:
        stamp = "" if self.args.no_timestamp else "%12.6f  " % event.timestamp
        name = evdev.code_label(event.type, event.code)
        value = str(event.value)
        if self.args.normalize:
            norm = self.normalized(event)
            if norm is not None:
                value = "%+.3f  (raw %d)" % (norm, event.value)
        print(
            "%s%-6s  %-34s = %s"
            % (stamp, evdev.ev_type_name(event.type), name, value)
        )

    def emit_json(self, event: evdev.InputEvent) -> None:
        payload = {
            "t": round(event.timestamp, 6),
            "type": evdev.ev_type_name(event.type),
            "code": event.code,
            "name": evdev.code_name(event.type, event.code),
            "value": event.value,
        }
        if event.type == evdev.EV_ABS:
            # Stable schema: unknown ranges are null rather than missing.
            info = self.absinfo.get(event.code)
            payload["normalized"] = self.normalized(event)
            payload["min"] = info.minimum if info else None
            payload["max"] = info.maximum if info else None
        print(json.dumps(payload, separators=(",", ":")), flush=True)

    def emit_csv(self, event: evdev.InputEvent) -> None:
        if self.writer is None:
            self.writer = csv.writer(sys.stdout)
        if not self.csv_header_written and not self.args.no_header:
            header = ["t", "type", "code", "name", "value"]
            if self.args.normalize:
                header.append("normalized")
            self.writer.writerow(header)
            self.csv_header_written = True
        row: List[object] = [
            "%.6f" % event.timestamp,
            evdev.ev_type_name(event.type),
            event.code,
            evdev.code_name(event.type, event.code),
            event.value,
        ]
        if self.args.normalize:
            norm = self.normalized(event)
            row.append("" if norm is None else norm)
        self.writer.writerow(row)
        sys.stdout.flush()

    def emit_state(self, event: evdev.InputEvent) -> None:
        """Print the whole button/axis state once per frame (SYN_REPORT)."""
        if event.type != evdev.EV_SYN or event.code != evdev.SYN_REPORT:
            return

        held = [c for c, v in sorted(self.buttons.items()) if v]
        if held:
            buttons_text = " ".join(evdev.code_name(evdev.EV_KEY, c) for c in held)
        else:
            buttons_text = "-"
        if self.axes:
            axes_text = " ".join(
                "%s=%d" % (evdev.code_name(evdev.EV_ABS, c), v)
                for c, v in sorted(self.axes.items())
            )
        else:
            axes_text = "-"
        stamp = "" if self.args.no_timestamp else "%12.6f  " % event.timestamp
        print("%sbuttons: %s" % (stamp, buttons_text))
        print("%saxes:    %s" % (" " * len(stamp), axes_text))
        sys.stdout.flush()


def cmd_monitor(args: argparse.Namespace) -> int:
    device = resolve(args.device, wait=args.wait)
    with open_gamepad(device, grab=args.grab) as handle:
        caps = handle.capabilities()
        absinfo = handle.absinfo_all(caps.get(evdev.EV_ABS, []))
        monitor = Monitor(args, caps, absinfo, handle=handle)

        if not args.no_header and args.format in ("text", "state"):
            info = ""
            if device.lsusb and device.lsusb.description:
                info = " [%s, %s]" % (device.lsusb.usb_id, device.lsusb.description)
            print(
                "# %s -> %s%s; %d buttons, %d axes%s"
                % (
                    device.name,
                    device.path,
                    info,
                    len(caps.get(evdev.EV_KEY, [])),
                    len(caps.get(evdev.EV_ABS, [])),
                    " (grabbed)" if args.grab else "",
                ),
                file=sys.stderr,
            )

        started = time.monotonic()
        emitted = 0
        try:
            while True:
                if args.duration is not None and time.monotonic() - started >= args.duration:
                    break
                try:
                    if not select.select([handle.fd], [], [], 0.25)[0]:
                        continue
                    events = handle.read_events()
                except OSError as exc:
                    if exc.errno in (errno.ENODEV, errno.ENXIO, errno.EBADF):
                        # Unplugged mid-stream: a message, not a traceback.
                        print(
                            "gamepad disconnected: %s" % (exc.strerror or device.path),
                            file=sys.stderr,
                        )
                        return 0
                    raise

                for event in events:
                    if not monitor.feed(event):
                        continue
                    if not monitor.accepts(event):
                        continue
                    monitor.emit(event)
                    emitted += 1
                    if args.count is not None and emitted >= args.count:
                        return 0
        except KeyboardInterrupt:
            print("", file=sys.stderr)
            return 0
        finally:
            if args.grab:
                try:
                    handle.grab(False)
                except OSError:
                    pass
    return 0


# ---------------------------------------------------------------------------- main


class _TypeListAction(argparse.Action):
    """--type EV_KEY,ABS -> [1, 3]"""

    def __call__(self, parser, namespace, values, option_string=None):
        current = list(getattr(namespace, self.dest) or [])
        for value in values.split(","):
            value = value.strip()
            if not value:
                continue
            try:
                current.append(evdev.resolve_ev_type(value))
            except ValueError:
                parser.error("unknown event type: %r" % value)
        setattr(namespace, self.dest, current)


class _CodeListAction(argparse.Action):
    """--code BTN_SOUTH,ABS_X,304 -> [304, 0, 304]"""

    def __call__(self, parser, namespace, values, option_string=None):
        current = list(getattr(namespace, self.dest) or [])
        for value in values.split(","):
            value = value.strip()
            if not value:
                continue
            try:
                current.append(evdev.resolve_code_any(value))
            except ValueError:
                parser.error("unknown code: %r" % value)
        setattr(namespace, self.dest, current)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Read raw data from a Linux gamepad (evdev), with dynamic device "
                    "selection and dynamic button/axis discovery.",
        epilog="The device may be given as an index from `%(prog)s list`, a /dev path, "
               "a /dev/input/by-id name, a USB id (0079:0006) or part of the name.",
    )
    parser.add_argument("--version", action="version", version="%s %s" % (PROG, __version__))
    subparsers = parser.add_subparsers(dest="command")

    list_parser = subparsers.add_parser("list", help="list gamepads and USB devices")
    list_parser.add_argument("--all", action="store_true", help="include non-gamepad input devices")
    list_parser.add_argument("--usb", action="store_true", help="show lsusb devices and their input nodes")
    list_parser.add_argument("--json", action="store_true", help="machine readable output")
    list_parser.set_defaults(func=cmd_list)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-d", "--device",
        help="gamepad to use: index, /dev path, by-id name, vendor:product or name substring "
             "(default: $VIBEGAMEPADCTL_DEVICE, else the only gamepad found)",
    )

    for name, func, text in (
        ("info", cmd_info, "show device description, every button and every axis"),
        ("monitor", cmd_monitor, "stream raw events from the gamepad"),
    ):
        sub = subparsers.add_parser(name, parents=[common], help=text)
        if name == "info":
            sub.add_argument("--json", action="store_true", help="machine readable output")
        else:
            sub.add_argument("--format", choices=("text", "json", "csv", "state"), default="text",
                             help="text (default), json (JSON Lines), csv or state (full state per frame)")
            sub.add_argument("--type", action=_TypeListAction, metavar="EV_TYPE",
                             help="only these event types, e.g. EV_KEY,EV_ABS")
            sub.add_argument("--code", action=_CodeListAction, metavar="CODE",
                             help="only these codes, e.g. BTN_SOUTH,ABS_X")
            sub.add_argument("--normalize", action="store_true",
                             help="also show axis values as -1..1 (centred) or 0..1")
            sub.add_argument("--count", type=int, metavar="N", help="stop after N events")
            sub.add_argument("--duration", type=float, metavar="SECONDS", help="stop after a while")
            sub.add_argument("--wait", action="store_true",
                             help="if no gamepad is connected, wait for one to appear "
                                  "instead of exiting")
            sub.add_argument("--grab", action="store_true",
                             help="grab the device exclusively (other apps get no input)")
            sub.add_argument("--no-syn", action="store_true", help="hide EV_SYN events")
            sub.add_argument("--no-timestamp", action="store_true", help="hide timestamps")
            sub.add_argument("--no-header", action="store_true", help="hide the CSV header / device banner")
        sub.set_defaults(func=func)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2

    # Ctrl-C should not traceback anywhere in the tool.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        return 0
    except BrokenPipeError:
        # e.g. `vibegamepadctl monitor | head`: silence the shutdown flush too.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
