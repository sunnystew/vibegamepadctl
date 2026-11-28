#!/usr/bin/env python3
"""Summarise a `vibegamepadctl monitor --format json` capture.

Reports which buttons fired, the observed range of every axis, and the codes the
device advertises that never appeared in the capture.

    ./bin/vibegamepadctl monitor -d 0 --format json --duration 60 > pad.jsonl
    python3 scripts/summarise_capture.py pad.jsonl
    python3 scripts/summarise_capture.py - < pad.jsonl      # or from stdin
    python3 scripts/summarise_capture.py --json pad.jsonl   # machine readable

The "advertised" side is read from the live gamepad (same -d forms as the tool);
an axis that advertises itself but never moves is exactly what the summary calls
out. Use --no-device to analyse a capture with no pad attached.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.isdir(os.path.join(REPO_ROOT, "vibegamepadctl")):
    sys.path.insert(0, REPO_ROOT)

from vibegamepadctl import devices, evdev  # noqa: E402


# --------------------------------------------------------------------- capture I/O


def load_capture(path):
    """Return (events, skipped_lines)."""
    if path == "-":
        stream = sys.stdin
        close = False
    else:
        try:
            stream = open(path, "r", encoding="utf-8")
        except OSError as exc:
            raise SystemExit("cannot read %s: %s" % (path, exc.strerror))
        close = True

    events = []
    skipped = 0
    try:
        for line in stream:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                skipped += 1
                continue
            if not isinstance(event, dict) or "type" not in event or "code" not in event:
                skipped += 1
                continue
            events.append(event)
    finally:
        if close:
            stream.close()
    return events, skipped


# ----------------------------------------------------------------- advertised side


def advertised(device_spec):
    """Ask the live gamepad what it offers.

    Returns (device, key_codes, abs_codes, ranges) where ranges maps abs code to
    (min, max). Returns (None, [], [], {}) when no device is available.
    """
    try:
        device = devices.select_device(device_spec)
    except LookupError as exc:
        print("note: %s" % exc, file=sys.stderr)
        print("note: reporting only what the capture contains\n", file=sys.stderr)
        return None, [], [], {}

    key_codes = list(device.key_codes)
    abs_codes = list(device.abs_codes)
    ranges = {}
    try:
        with evdev.GamepadDevice(device.path) as handle:
            caps = handle.capabilities()
            if caps.get(evdev.EV_KEY):
                key_codes = list(caps[evdev.EV_KEY])
            if caps.get(evdev.EV_ABS):
                abs_codes = list(caps[evdev.EV_ABS])
            for code, info in handle.absinfo_all(abs_codes).items():
                ranges[code] = (info.minimum, info.maximum)
    except (PermissionError, OSError) as exc:
        print("note: cannot open %s (%s); using sysfs capabilities only\n"
              % (device.path, getattr(exc, "strerror", exc)), file=sys.stderr)
    return device, key_codes, abs_codes, ranges


# ----------------------------------------------------------------------- analysis


def analyse(events, key_codes, abs_codes, device_ranges):
    presses = collections.Counter()
    releases = collections.Counter()
    last_state = {}
    axis_min = {}
    axis_max = {}
    axis_events = collections.Counter()
    capture_ranges = {}
    frames = 0
    first_t = last_t = None

    for event in events:
        stamp = event.get("t")
        if isinstance(stamp, (int, float)):
            first_t = stamp if first_t is None else min(first_t, stamp)
            last_t = stamp if last_t is None else max(last_t, stamp)

        etype = event.get("type")
        code = event.get("code")
        value = event.get("value")

        if etype == "EV_SYN" and event.get("name") == "SYN_REPORT":
            frames += 1
        elif etype == "EV_KEY":
            if value == 1:
                presses[code] += 1
            elif value == 0:
                releases[code] += 1
            last_state[code] = value
        elif etype == "EV_ABS":
            axis_events[code] += 1
            axis_min[code] = value if code not in axis_min else min(axis_min[code], value)
            axis_max[code] = value if code not in axis_max else max(axis_max[code], value)
            if event.get("min") is not None and event.get("max") is not None:
                capture_ranges[code] = (event["min"], event["max"])

    result = {
        "events": len(events),
        "frames": frames,
        "duration": None if first_t is None else round(last_t - first_t, 3),
        "presses": dict(presses),
        "releases": dict(releases),
        "held_at_end": sorted(c for c, v in last_state.items() if v),
        "axis_min": dict(axis_min),
        "axis_max": dict(axis_max),
        "axis_events": dict(axis_events),
        "advertised_buttons": sorted(key_codes),
        "advertised_axes": sorted(abs_codes),
        "device_ranges": {str(k): list(v) for k, v in device_ranges.items()},
    }
    result["ranges"] = {
        str(code): list(capture_ranges.get(code, device_ranges.get(code, (None, None))))
        for code in abs_codes or axis_min
    }

    result["missing_buttons"] = [c for c in sorted(key_codes) if c not in presses]
    result["missing_axes"] = [c for c in sorted(abs_codes) if c not in axis_events]
    result["unexpected_buttons"] = [c for c in sorted(presses) if key_codes and c not in key_codes]
    result["unexpected_axes"] = [c for c in sorted(axis_events) if abs_codes and c not in abs_codes]
    result["unreleased"] = [c for c in sorted(presses) if presses[c] > releases[c]]
    result["double_presses"] = [c for c in sorted(presses) if presses[c] > 1]
    return result


def axis_coverage(code, summary):
    """full / partial / static / unseen, for one axis."""
    seen = summary["axis_events"].get(code, 0)
    if not seen:
        return "unseen"
    low = summary["axis_min"][code]
    high = summary["axis_max"][code]
    if low == high:
        return "static"
    device_range = summary["ranges"].get(str(code)) or [None, None]
    dev_min, dev_max = device_range
    if dev_min is None or dev_max is None:
        return "moved (no advertised range)"
    if low <= dev_min and high >= dev_max:
        return "full range"
    return "partial"


# ------------------------------------------------------------------------ output


def render_text(summary, capture_name):
    out = []
    add = out.append
    duration = summary["duration"]
    add("Capture   %s" % capture_name)
    add("Events    %d%s%s"
        % (summary["events"],
           ", %d frame(s)" % summary["frames"] if summary["frames"] else "",
           ", %.1f s" % duration if duration else ""))

    buttons = summary["advertised_buttons"]
    fired = [c for c in buttons if c in summary["presses"]]
    add("")
    add("Buttons   %s"
        % ("%d advertised, %d fired, %d missing, %d unexpected"
           % (len(buttons), len(fired), len(summary["missing_buttons"]),
              len(summary["unexpected_buttons"]))
           if buttons else "%d fired (device not consulted)" % len(summary["presses"])))

    rows = []
    for code in sorted(set(buttons) | set(summary["presses"])):
        name = evdev.code_label(evdev.EV_KEY, code)
        presses = summary["presses"].get(code, 0)
        releases = summary["releases"].get(code, 0)
        if code not in buttons and buttons:
            note = "NOT ADVERTISED"
        elif presses == 0:
            note = "never pressed"
        elif presses > releases:
            note = "still held at end"
            if presses > 1:
                note += ", pressed %d times" % presses
        elif presses > 1:
            note = "pressed %d times" % presses
        else:
            note = "ok"
        rows.append((name, presses, releases, note))
    if rows:
        width = max(len(r[0]) for r in rows)
        add("  %-*s  %7s  %8s  %s" % (width, "BUTTON", "PRESSES", "RELEASES", "RESULT"))
        for name, presses, releases, note in rows:
            add("  %-*s  %7d  %8d  %s" % (width, name, presses, releases, note))
    else:
        add("  (no EV_KEY events in the capture)")

    axes = summary["advertised_axes"]
    moved = [c for c in axes if c in summary["axis_events"]]
    add("")
    add("Axes      %s"
        % ("%d advertised, %d moved, %d missing"
           % (len(axes), len(moved), len(summary["missing_axes"]))
           if axes else "%d moved (device not consulted)" % len(summary["axis_events"])))

    axis_rows = []
    for code in sorted(set(axes) | set(summary["axis_events"])):
        name = evdev.code_name(evdev.EV_ABS, code)
        if code not in summary["axis_events"]:
            axis_rows.append((name, "-", "-", "[%s, %s]" % tuple(
                summary["ranges"].get(str(code), [None, None])), "-", "unseen"))
            continue
        low = summary["axis_min"][code]
        high = summary["axis_max"][code]
        device_range = summary["ranges"].get(str(code)) or [None, None]
        shown = "[%s, %s]" % (device_range[0], device_range[1])
        if device_range[0] is None:
            shown = "unknown"
        axis_rows.append((name, low, high, shown, summary["axis_events"][code],
                          axis_coverage(code, summary)))
    if axis_rows:
        name_w = max(len(r[0]) for r in axis_rows)
        add("  %-*s  %6s  %6s  %-14s  %6s  %s"
            % (name_w, "AXIS", "MIN", "MAX", "DEVICE RANGE", "EVENTS", "RESULT"))
        for row in axis_rows:
            add("  %-*s  %6s  %6s  %-14s  %6s  %s" % (name_w, row[0], row[1], row[2],
                                                      row[3], row[4], row[5]))
    else:
        add("  (no EV_ABS events in the capture)")

    problems = []
    if summary["missing_buttons"]:
        problems.append("buttons advertised but never pressed: %s"
                        % ", ".join(evdev.code_name(evdev.EV_KEY, c)
                                    for c in summary["missing_buttons"]))
    if summary["missing_axes"]:
        problems.append("axes advertised but never moved: %s"
                        % ", ".join(evdev.code_name(evdev.EV_ABS, c)
                                    for c in summary["missing_axes"]))
    if summary["unexpected_buttons"]:
        problems.append("buttons seen but not advertised: %s"
                        % ", ".join(evdev.code_name(evdev.EV_KEY, c)
                                    for c in summary["unexpected_buttons"]))
    if summary["unexpected_axes"]:
        problems.append("axes seen but not advertised: %s"
                        % ", ".join(evdev.code_name(evdev.EV_ABS, c)
                                    for c in summary["unexpected_axes"]))
    if summary["unreleased"]:
        problems.append("buttons pressed and not released: %s"
                        % ", ".join(evdev.code_name(evdev.EV_KEY, c)
                                    for c in summary["unreleased"]))

    add("")
    if problems:
        for problem in problems:
            add("NOTE      %s" % problem)
    else:
        add("NOTE      every advertised button and axis appeared; nothing unexpected")
    return "\n".join(out)


def render_json(summary, capture_name):
    return json.dumps({"capture": capture_name, **summary}, indent=2, sort_keys=True)


# -------------------------------------------------------------------------- main


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Summarise a `vibegamepadctl monitor --format json` capture: "
                    "buttons that fired, axis ranges, and advertised codes that never appeared.")
    parser.add_argument("capture", nargs="?", default="-",
                        help="JSON Lines capture file, or - for stdin (default)")
    parser.add_argument("-d", "--device", help="gamepad used for the advertised codes "
                        "(same forms as vibegamepadctl; default: the only gamepad)")
    parser.add_argument("--no-device", action="store_true",
                        help="do not consult a gamepad; summarise the capture alone")
    parser.add_argument("--json", action="store_true", help="machine readable summary")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when advertised codes are missing or buttons were not released")
    args = parser.parse_args(argv)

    events, skipped = load_capture(args.capture)
    if skipped:
        print("note: skipped %d unreadable line(s)" % skipped, file=sys.stderr)
    if not events:
        print("no usable events in %s" % args.capture, file=sys.stderr)
        return 1

    if args.no_device:
        device, key_codes, abs_codes, ranges = None, [], [], {}
    else:
        device, key_codes, abs_codes, ranges = advertised(args.device)

    summary = analyse(events, key_codes, abs_codes, ranges)
    if device is not None:
        summary["device"] = {"path": device.path, "name": device.name,
                             "usb_id": device.usb_id if device.vendor else None}

    capture_name = "stdin" if args.capture == "-" else args.capture
    print(render_json(summary, capture_name) if args.json
          else render_text(summary, capture_name))

    if args.strict and (summary["missing_buttons"] or summary["missing_axes"]
                        or summary["unreleased"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
