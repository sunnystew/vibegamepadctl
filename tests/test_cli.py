"""Tests for the CLI layer: monitor formatting, drop recovery and the event loop.

Synthetic devices only; no gamepad and no special permissions required.
"""

import contextlib
import csv
import errno
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from vibegamepadctl import cli, devices, evdev


def make_event(type_, code, value, timestamp=1.0):
    sec = int(timestamp)
    return evdev.InputEvent(sec, int(round((timestamp - sec) * 1_000_000)), type_, code, value)


def key(code, value):
    return make_event(evdev.EV_KEY, code, value)


def axis(code, value):
    return make_event(evdev.EV_ABS, code, value)


def syn(code=evdev.SYN_REPORT):
    return make_event(evdev.EV_SYN, code, 0)


class FakeHandle:
    """An open device whose reported state is whatever the test says."""

    def __init__(self, axes=None, keys=None, fd=-1):
        self.axes = dict(axes or {})
        self.keys = list(keys or [])
        self.fd = fd
        self.path = "/dev/input/event0"
        self.grabbed = False

    def capabilities(self):
        return {evdev.EV_KEY: [0x130, 0x131], evdev.EV_ABS: sorted(self.axes)}

    def absinfo(self, code):
        if code not in self.axes:
            return None
        return evdev.AbsInfo(code, self.axes[code], 0, 255, 0, 0, 0)

    def absinfo_all(self, codes):
        return {code: self.absinfo(code) for code in codes if code in self.axes}

    def key_state(self):
        return list(self.keys)

    def grab(self, on=True):
        self.grabbed = on

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


class MonitorTestCase(unittest.TestCase):
    def monitor(self, argv, caps=None, handle=None):
        args = cli.build_parser().parse_args(["monitor"] + argv)
        return cli.Monitor(
            args,
            caps if caps is not None else {evdev.EV_KEY: [0x130], evdev.EV_ABS: [0x00]},
            {},
            handle=handle,
        )

    def feed_all(self, monitor, events):
        """Drive events through the monitor exactly as cmd_monitor does."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for item in events:
                if monitor.feed(item) and monitor.accepts(item):
                    monitor.emit(item)
        return out.getvalue(), err.getvalue()


class StateFormatTests(MonitorTestCase):
    def test_state_prints_frames_with_no_syn(self):
        monitor = self.monitor(["--format", "state", "--no-syn", "--no-timestamp"])
        out, _ = self.feed_all(monitor, [key(0x130, 1), axis(0x00, 255), syn()])
        self.assertIn("buttons: BTN_SOUTH", out)
        self.assertIn("ABS_X=255", out)

    def test_text_still_hides_syn_with_no_syn(self):
        monitor = self.monitor(["--no-syn", "--no-timestamp"])
        out, _ = self.feed_all(monitor, [key(0x130, 1), syn()])
        self.assertIn("BTN_SOUTH", out)
        self.assertNotIn("EV_SYN", out)

    def test_text_prints_syn_without_no_syn(self):
        monitor = self.monitor(["--no-timestamp"])
        out, _ = self.feed_all(monitor, [syn()])
        self.assertIn("SYN_REPORT", out)


class SynDroppedTests(MonitorTestCase):
    def test_stale_events_are_discarded_and_state_is_reread(self):
        handle = FakeHandle(axes={0x00: 128}, keys=[0x131])
        monitor = self.monitor(
            ["--format", "state", "--no-syn", "--no-timestamp"], handle=handle
        )
        out, err = self.feed_all(
            monitor,
            [
                key(0x130, 1),
                axis(0x00, 200),
                syn(),
                syn(evdev.SYN_DROPPED),
                key(0x130, 0),  # leftovers of the frame the kernel truncated
                axis(0x00, 250),
                syn(),
            ],
        )
        self.assertIn("SYN_DROPPED", err)
        self.assertEqual(monitor.drops, 1)
        # The stale values never reach the output; the frame after the drop shows
        # what the device reports right now.
        self.assertNotIn("250", out)
        frames = out.split("buttons:")
        self.assertEqual(len(frames), 3)
        self.assertIn("ABS_X=128", frames[-1])
        self.assertIn("BTN_EAST", frames[-1])
        self.assertNotIn("BTN_SOUTH", frames[-1])

    def test_json_capture_records_the_drop(self):
        handle = FakeHandle(axes={0x00: 128}, keys=[])
        monitor = self.monitor(["--format", "json"], handle=handle)
        out, _ = self.feed_all(monitor, [syn(evdev.SYN_DROPPED), axis(0x00, 250), syn()])
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["name"] for r in records], ["SYN_DROPPED", "SYN_REPORT"])
        self.assertEqual(records[0]["type"], "EV_SYN")
        self.assertEqual(records[0]["code"], evdev.SYN_DROPPED)

    def test_csv_capture_records_the_drop(self):
        handle = FakeHandle(axes={0x00: 128}, keys=[])
        monitor = self.monitor(["--format", "csv"], handle=handle)
        out, _ = self.feed_all(monitor, [syn(evdev.SYN_DROPPED), syn()])
        rows = list(csv.reader(out.splitlines()))
        self.assertEqual(rows[0], ["t", "type", "code", "name", "value"])
        self.assertEqual([row[3] for row in rows[1:]], ["SYN_DROPPED", "SYN_REPORT"])

    def test_the_drop_record_survives_no_syn(self):
        handle = FakeHandle(axes={0x00: 128}, keys=[])
        monitor = self.monitor(["--format", "json", "--no-syn"], handle=handle)
        out, _ = self.feed_all(
            monitor,
            [
                syn(evdev.SYN_DROPPED),
                key(0x130, 1),  # stale: belongs to the truncated frame
                syn(),
                key(0x131, 1),  # normal streaming resumes after the resync
                syn(),
            ],
        )
        names = [json.loads(line)["name"] for line in out.splitlines()]
        self.assertEqual(names, ["SYN_DROPPED", "BTN_EAST"])

    def test_drop_without_a_handle_only_clears_state(self):
        monitor = self.monitor(["--format", "state", "--no-syn", "--no-timestamp"])
        out, _ = self.feed_all(
            monitor,
            [key(0x130, 1), syn(), syn(evdev.SYN_DROPPED), syn()],
        )
        self.assertIn("buttons: -", out)


class MonitorLoopTests(unittest.TestCase):
    def test_unplug_is_reported_without_a_traceback(self):
        read_end, write_end = os.pipe()
        self.addCleanup(os.close, read_end)
        self.addCleanup(os.close, write_end)

        class Unpluggable(FakeHandle):
            def read_events(self):
                raise OSError(errno.ENODEV, "No such device")

        handle = Unpluggable(fd=read_end)
        device = SimpleNamespace(name="Fake pad", path="/dev/input/event0", lsusb=None)
        os.write(write_end, b"x")  # make select() report the node as readable

        err = io.StringIO()
        with mock.patch.object(cli, "resolve", return_value=device), \
                mock.patch.object(cli, "open_gamepad", return_value=handle), \
                contextlib.redirect_stderr(err):
            code = cli.main(["monitor", "--no-header"])

        self.assertEqual(code, 0)
        self.assertIn("gamepad disconnected", err.getvalue())


class WaitTests(unittest.TestCase):
    def test_wait_retries_until_a_gamepad_appears(self):
        device = SimpleNamespace(path="/dev/input/event0", name="Fake pad")
        missing = devices.DeviceSelectionError("No gamepad found.")
        with mock.patch.object(
            cli.devices, "select_device", side_effect=[missing, missing, device]
        ) as select, mock.patch.object(cli.time, "sleep") as sleep:
            self.assertIs(cli.resolve("pad", wait=True), device)
        self.assertEqual(select.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_without_wait_a_missing_gamepad_exits(self):
        with mock.patch.object(
            cli.devices,
            "select_device",
            side_effect=devices.DeviceSelectionError("No gamepad found."),
        ):
            with self.assertRaises(SystemExit):
                cli.resolve("pad")


if __name__ == "__main__":
    unittest.main()
