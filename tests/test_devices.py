"""Tests for device enumeration (sysfs) and device selection.

Everything here is synthetic: fake sysfs trees, fake lsusb output and fake
InputDevice objects. No gamepad, no /dev/input access, no root.
"""

import os
import tempfile
import unittest
from unittest import mock

from vibegamepadctl import devices


# --------------------------------------------------------------------- fixtures


def encode_bitmap(codes):
    """Encode codes the way sysfs prints a capability bitmap (high word first)."""
    width = devices.evdev.BITS_PER_LONG
    highest = max(codes) if codes else 0
    words = highest // width + 1
    value = 0
    for code in codes:
        value |= 1 << code
    parts = []
    for _ in range(words):
        parts.append("%x" % (value & ((1 << width) - 1)))
        value >>= width
    return " ".join(reversed(parts))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_device_attrs(device_dir, name="Test Pad", bustype=0x03, vendor=0x0079,
                       product=0x0006, version=0x0110, keys=(0x120, 0x121),
                       axes=(0x00, 0x01), ev=(0, 1, 3)):
    """Write the sysfs attribute files that describe one input device."""
    write(os.path.join(device_dir, "name"), name + "\n")
    write(os.path.join(device_dir, "id", "bustype"), "%04x\n" % bustype)
    write(os.path.join(device_dir, "id", "vendor"), "%04x\n" % vendor)
    write(os.path.join(device_dir, "id", "product"), "%04x\n" % product)
    write(os.path.join(device_dir, "id", "version"), "%04x\n" % version)
    write(os.path.join(device_dir, "capabilities", "ev"), encode_bitmap(ev))
    write(os.path.join(device_dir, "capabilities", "key"), encode_bitmap(keys))
    write(os.path.join(device_dir, "capabilities", "abs"), encode_bitmap(axes))


def make_event_tree(root, index, **kwargs):
    """Create a sysfs lookalike for /sys/class/input/eventN; returns its path."""
    event_dir = os.path.join(root, "event%d" % index)
    write_device_attrs(os.path.join(event_dir, "device"), **kwargs)
    return event_dir


def fake_device(path="/dev/input/event0", name="Test Pad", vendor=0x0079,
                product=0x0006, keys=(0x120, 0x121), axes=(0x00, 0x01),
                phys="usb-0000:00:1d.0-1.5/input0", bustype=0x03):
    """An InputDevice as sysfs would describe it, without touching sysfs."""
    return devices.InputDevice(
        path=path,
        sysfs="",
        name=name,
        phys=phys,
        bustype=bustype,
        vendor=vendor,
        product=product,
        key_codes=tuple(keys),
        abs_codes=tuple(axes),
    )


# ----------------------------------------------------------------- sysfs readers


class SysfsValueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_read_hex_handles_sysfs_zero_padded_hex(self):
        path = os.path.join(self.tmp.name, "vendor")
        write(path, "0079\n")
        self.assertEqual(devices.read_hex(path), 0x0079)
        write(path, "1d6b\n")
        self.assertEqual(devices.read_hex(path), 0x1D6B)
        write(path, "zzz\n")
        self.assertEqual(devices.read_hex(path, default=7), 7)

    def test_read_int_is_decimal_while_read_hex_is_hex(self):
        path = os.path.join(self.tmp.name, "devnum")
        write(path, "005\n")
        self.assertEqual(devices.read_int(path), 5)
        # The same text means something different to each reader; sysfs uses
        # decimal for busnum/devnum and hex without 0x for id/*.
        write(path, "0079\n")
        self.assertEqual(devices.read_int(path), 79)
        self.assertEqual(devices.read_hex(path), 0x0079)

    def test_read_text_missing_file(self):
        missing = os.path.join(self.tmp.name, "nope")
        self.assertEqual(devices.read_text(missing), "")
        self.assertEqual(devices.read_text(missing, "fallback"), "fallback")


class UsbAncestorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_walks_up_to_the_usb_device(self):
        usb = os.path.join(self.tmp.name, "usb4", "4-1.5")
        interface = os.path.join(usb, "4-1.5:1.0", "0003:0079:0006.0002")
        input_dir = os.path.join(interface, "input", "input5")
        write(os.path.join(usb, "idVendor"), "0079\n")
        write(os.path.join(usb, "idProduct"), "0006\n")
        write(os.path.join(input_dir, "name"), "Microntek USB Joystick\n")
        self.assertEqual(os.path.realpath(devices.usb_ancestor(input_dir)),
                         os.path.realpath(usb))

    def test_non_usb_device_has_no_ancestor(self):
        platform = os.path.join(self.tmp.name, "platform", "PNP0C0C:00", "input", "input0")
        write(os.path.join(platform, "name"), "Power Button\n")
        self.assertIsNone(devices.usb_ancestor(platform))


# ------------------------------------------------------------------------- lsusb


class LsusbTests(unittest.TestCase):
    LSUSB_OUTPUT = """\
Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub
Bus 004 Device 003: ID 1c4f:0034 SiGma Micro XM102K Optical Wheel Mouse
Bus 004 Device 005: ID 0079:0006 DragonRise Inc. PC TWIN SHOCK Gamepad
not a device line at all
Bus 001 Device 002: ID 8087:0024 Intel Corp. Integrated Rate Matching Hub
"""

    def test_parses_lsusb_lines(self):
        run = mock.Mock(stdout=self.LSUSB_OUTPUT)
        with mock.patch.object(devices.shutil, "which", return_value="/usr/bin/lsusb"), \
                mock.patch.object(devices.subprocess, "run", return_value=run):
            entries = devices.lsusb_entries()

        self.assertEqual([e.usb_id for e in entries],
                         ["1d6b:0003", "1c4f:0034", "0079:0006", "8087:0024"])
        gamepad = entries[2]
        self.assertEqual((gamepad.bus, gamepad.device), (4, 5))
        self.assertEqual((gamepad.vendor, gamepad.product), (0x0079, 0x0006))
        self.assertEqual(gamepad.description, "DragonRise Inc. PC TWIN SHOCK Gamepad")

    def test_missing_lsusb_binary(self):
        with mock.patch.object(devices.shutil, "which", return_value=None):
            self.assertEqual(devices.lsusb_entries(), [])

    def test_lsusb_failure_is_not_fatal(self):
        with mock.patch.object(devices.shutil, "which", return_value="/usr/bin/lsusb"), \
                mock.patch.object(devices.subprocess, "run", side_effect=OSError("boom")):
            self.assertEqual(devices.lsusb_entries(), [])


# ----------------------------------------------------------------- enumeration


class LoadDeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sysfs = self.tmp.name
        patcher = mock.patch.object(devices, "SYSFS_INPUT", self.sysfs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_name_ids_and_capabilities(self):
        make_event_tree(self.sysfs, 0, name="Test Pad", keys=(0x120, 0x121, 0x12B),
                        axes=(0x00, 0x01, 0x10), ev=(0, 1, 3, 4))
        device = devices.load_device("/dev/input/event0")

        self.assertEqual(device.path, "/dev/input/event0")
        self.assertEqual(device.name, "Test Pad")
        self.assertEqual(device.usb_id, "0079:0006")
        self.assertEqual(device.bustype, 0x03)
        self.assertEqual(device.version, 0x0110)
        self.assertEqual(device.key_codes, (0x120, 0x121, 0x12B))
        self.assertEqual(device.abs_codes, (0x00, 0x01, 0x10))
        self.assertEqual((device.button_count, device.axis_count), (3, 3))
        self.assertTrue(device.is_gamepad)

    def test_missing_capability_files_are_not_fatal(self):
        event_dir = make_event_tree(self.sysfs, 0, keys=(), axes=(), ev=(0,))
        os.remove(os.path.join(event_dir, "device", "capabilities", "key"))
        os.remove(os.path.join(event_dir, "device", "capabilities", "abs"))
        device = devices.load_device("/dev/input/event0")
        self.assertEqual(device.key_codes, ())
        self.assertEqual(device.abs_codes, ())
        self.assertFalse(device.is_gamepad)

    def test_usb_ids_and_lsusb_entry_are_attached(self):
        usb = os.path.join(self.sysfs, "usb4", "4-1.5")
        input_dir = os.path.join(usb, "4-1.5:1.0", "0003:0079:0006.0002", "input", "input5")
        write(os.path.join(usb, "idVendor"), "0079\n")
        write(os.path.join(usb, "idProduct"), "0006\n")
        write(os.path.join(usb, "busnum"), "4\n")
        write(os.path.join(usb, "devnum"), "5\n")
        write_device_attrs(input_dir, name="Microntek USB Joystick")

        # Real sysfs links eventN/device into the USB input node; do the same.
        os.makedirs(os.path.join(self.sysfs, "event0"))
        os.symlink(input_dir, os.path.join(self.sysfs, "event0", "device"))

        entry = devices.LsusbEntry(bus=4, device=5, vendor=0x0079, product=0x0006,
                                   description="DragonRise Inc. PC TWIN SHOCK Gamepad")
        lookup = {
            (0x0079, 0x0006, 4, 5): entry,
            (0x0079, 0x0006, 0, 0): entry,
        }
        device = devices.load_device("/dev/input/event0", lookup)

        self.assertEqual((device.usb_busnum, device.usb_devnum), (4, 5))
        self.assertIs(device.lsusb, entry)
        self.assertEqual(device.describe(), "DragonRise Inc. PC TWIN SHOCK Gamepad")

    def test_no_usb_ancestor_leaves_ids_from_sysfs(self):
        make_event_tree(self.sysfs, 0, name="Pad", bustype=0x05, vendor=0x0A0B,
                        product=0x0C0D)
        device = devices.load_device("/dev/input/event0")
        self.assertEqual((device.vendor, device.product), (0x0A0B, 0x0C0D))
        self.assertIsNone(device.lsusb)
        self.assertEqual(device.describe(), "Pad")


class FindDevicesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sysfs = os.path.join(self.tmp.name, "sys")
        self.devinput = os.path.join(self.tmp.name, "dev")
        os.makedirs(self.devinput, exist_ok=True)
        for target, value in (("SYSFS_INPUT", self.sysfs), ("DEV_INPUT", self.devinput)):
            patcher = mock.patch.object(devices, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Enumeration must not depend on this machine's lsusb output.
        patcher = mock.patch.object(devices, "lsusb_entries", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

        make_event_tree(self.sysfs, 2, name="Keyboard", bustype=0x11,
                        vendor=0x0001, product=0x0001, keys=(0x1E, 0x30), axes=(),
                        ev=(0, 1))
        # The pad hangs off a USB device, the way real hardware does, so the
        # lsusb correlation can match on bus/devnum.
        usb = os.path.join(self.sysfs, "usb4", "4-1.5")
        input_dir = os.path.join(usb, "4-1.5:1.0", "0003:0079:0006.0002", "input", "input5")
        write(os.path.join(usb, "idVendor"), "0079\n")
        write(os.path.join(usb, "idProduct"), "0006\n")
        write(os.path.join(usb, "busnum"), "4\n")
        write(os.path.join(usb, "devnum"), "5\n")
        write_device_attrs(input_dir, name="Gamepad", keys=(0x120, 0x121), axes=(0x00, 0x01))
        os.makedirs(os.path.join(self.sysfs, "event4"))
        os.symlink(input_dir, os.path.join(self.sysfs, "event4", "device"))

    def test_gamepads_come_first_and_non_gamepads_can_be_hidden(self):
        found = devices.find_devices()
        self.assertEqual([os.path.basename(d.path) for d in found], ["event4", "event2"])
        self.assertTrue(found[0].is_gamepad)
        self.assertFalse(found[1].is_gamepad)

        only_pads = devices.find_devices(include_non_gamepads=False)
        self.assertEqual([os.path.basename(d.path) for d in only_pads], ["event4"])

    def test_paths_use_the_configured_dev_input(self):
        for device in devices.find_devices():
            self.assertTrue(device.path.startswith(self.devinput + os.sep))

    def test_lsusb_description_is_correlated(self):
        entry = devices.LsusbEntry(bus=4, device=5, vendor=0x0079, product=0x0006,
                                   description="DragonRise Inc. PC TWIN SHOCK Gamepad")
        with mock.patch.object(devices, "lsusb_entries", return_value=[entry]):
            found = devices.find_devices(include_non_gamepads=False)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].usb_busnum, found[0].usb_devnum), (4, 5))
        self.assertEqual(found[0].lsusb, entry)
        self.assertEqual(found[0].describe(),
                         "DragonRise Inc. PC TWIN SHOCK Gamepad")

    def test_device_without_lsusb_entry_uses_its_evdev_name(self):
        found = devices.find_devices(include_non_gamepads=False)
        self.assertIsNone(found[0].lsusb)
        self.assertEqual(found[0].describe(), "Gamepad")


class GamepadHeuristicTests(unittest.TestCase):
    def test_gamepad_buttons_make_a_gamepad(self):
        self.assertTrue(fake_device(keys=(0x130,), axes=()).is_gamepad)
        self.assertTrue(fake_device(keys=(0x1C0,), axes=()).is_gamepad)
        self.assertTrue(fake_device(keys=(0x160,), axes=()).is_gamepad)

    def test_two_axes_without_buttons_make_a_gamepad(self):
        self.assertTrue(fake_device(keys=(), axes=(0x00, 0x01)).is_gamepad)

    def test_keyboard_is_not_a_gamepad(self):
        self.assertFalse(fake_device(keys=(0x1E, 0x30), axes=()).is_gamepad)


# ------------------------------------------------------------------- selection


class SelectDeviceTests(unittest.TestCase):
    def setUp(self):
        self.one = fake_device("/dev/input/event0", "Pad One")
        self.two = fake_device("/dev/input/event1", "Pad Two", product=0x028E)
        self.keyboard = fake_device("/dev/input/event2", "Keyboard", keys=(0x1E,),
                                    axes=(), vendor=0x0001, product=0x0001)

    def test_default_used_when_only_one_gamepad(self):
        self.assertIs(devices.select_device(None, [self.one, self.keyboard]), self.one)

    def test_default_ambiguous_with_several_gamepads(self):
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device(None, [self.one, self.two])
        self.assertIn("Several gamepads are connected", str(caught.exception))
        self.assertIn("[0]", str(caught.exception))

    def test_no_gamepad_at_all(self):
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device(None, [self.keyboard])
        self.assertIn("No gamepad found", str(caught.exception))
        self.assertIn("list --all", str(caught.exception))

    def test_select_by_index_and_hash_index(self):
        pool = [self.one, self.two]
        self.assertIs(devices.select_device("1", pool), self.two)
        self.assertIs(devices.select_device("#0", pool), self.one)
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device("9", pool)
        self.assertIn("No device at index 9", str(caught.exception))

    def test_select_by_path_and_symlink(self):
        pool = [self.one, self.two]
        self.assertIs(devices.select_device("/dev/input/event1", pool), self.two)
        with tempfile.TemporaryDirectory() as tmp:
            link = os.path.join(tmp, "pad")
            os.symlink(self.two.path, link)
            self.assertIs(devices.select_device(link, pool), self.two)

    def test_select_by_existing_node_not_in_sysfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = os.path.join(tmp, "event9")
            open(node, "w").close()
            device = devices.select_device(node, [self.one])
        self.assertEqual(device.path, node)
        self.assertEqual(device.name, "event9")

    def test_select_by_usb_id(self):
        self.assertIs(devices.select_device("0079:0006", [self.one, self.two]), self.one)
        self.assertIs(devices.select_device("usb:0079:028e", [self.one, self.two]), self.two)

    def test_select_by_ambiguous_usb_id(self):
        twin = fake_device("/dev/input/event3", "Pad One Twin")
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device("0079:0006", [self.one, twin])
        self.assertIn("Several devices match 0079:0006", str(caught.exception))

    def test_select_by_unknown_usb_id(self):
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device("dead:beef", [self.one])
        self.assertIn("list --usb", str(caught.exception))

    def test_select_by_name_substring(self):
        self.assertIs(devices.select_device("pad two", [self.one, self.two]), self.two)
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device("pad", [self.one, self.two])
        self.assertIn("Several devices match", str(caught.exception))

    def test_select_by_phys_substring_including_slash(self):
        other = fake_device("/dev/input/event4", "Other", phys="usb-0000:00:1d.0-1.2/input0")
        self.assertIs(devices.select_device("1.2/input0", [self.one, other]), other)
        self.assertIs(devices.select_device("usb-0000:00:1d.0-1.5", [self.one, other]), self.one)

    def test_select_by_by_id_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.join(tmp, "event0")
            open(real, "w").close()
            by_id = os.path.join(tmp, "by-id")
            os.makedirs(by_id)
            os.symlink(real, os.path.join(by_id, "usb-Pad-event-joystick"))
            device = fake_device(real, "Pad One")
            with mock.patch.object(devices, "DEV_INPUT_BY_ID", by_id):
                self.assertIs(
                    devices.select_device("usb-Pad-event-joystick", [device, self.two]),
                    device,
                )

    def test_unknown_spec_lists_choices(self):
        with self.assertRaises(devices.DeviceSelectionError) as caught:
            devices.select_device("nonsense", [self.one])
        message = str(caught.exception)
        self.assertIn("Cannot find device 'nonsense'", message)
        self.assertIn("/dev/input/event0", message)

    def test_non_gamepads_only_when_not_filtered(self):
        with self.assertRaises(devices.DeviceSelectionError):
            devices.select_device("keyboard", [self.keyboard])
        self.assertIs(
            devices.select_device("keyboard", [self.keyboard], gamepads_only=False),
            self.keyboard,
        )

    def test_describe_choices(self):
        text = devices.describe_choices([self.one, self.two])
        self.assertIn("Available devices:", text)
        self.assertIn("[0] /dev/input/event0", text)
        self.assertIn("[1] /dev/input/event1", text)
        self.assertIn("2 buttons, 2 axes", text)


if __name__ == "__main__":
    unittest.main()
