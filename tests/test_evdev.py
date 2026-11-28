"""Tests for the evdev layer: binary decoding and capability bitmaps.

Synthetic data only; no gamepad or special permissions required.
"""

import unittest

from vibegamepadctl import evdev


def pack_event(sec, usec, type_, code, value):
    return evdev.EVENT_STRUCT.pack(sec, usec, type_, code, value)


class EventDecodingTests(unittest.TestCase):
    def test_struct_size_is_platform_input_event(self):
        # 64-bit Linux: 16-byte timeval + 2 + 2 + 4. 32-bit: 8 + 2 + 2 + 4.
        self.assertIn(evdev.EVENT_SIZE, (16, 24))

    def test_parse_multiple_events(self):
        buffer = (
            pack_event(100, 250000, evdev.EV_KEY, 0x130, 1)
            + pack_event(100, 250000, evdev.EV_ABS, 0x00, -32768)
            + pack_event(100, 250000, evdev.EV_SYN, evdev.SYN_REPORT, 0)
        )
        events, leftover = evdev.parse_events(buffer)
        self.assertEqual(leftover, b"")
        self.assertEqual([e.type for e in events], [evdev.EV_KEY, evdev.EV_ABS, evdev.EV_SYN])
        self.assertEqual(events[0].code, 0x130)
        self.assertEqual(events[0].value, 1)
        self.assertEqual(events[1].value, -32768)
        self.assertAlmostEqual(events[0].timestamp, 100.25)

    def test_partial_event_is_kept(self):
        buffer = pack_event(1, 0, evdev.EV_KEY, 0x130, 1) + b"\x01\x02\x03"
        events, leftover = evdev.parse_events(buffer)
        self.assertEqual(len(events), 1)
        self.assertEqual(leftover, b"\x01\x02\x03")

    def test_pending_bytes_complete_next_event(self):
        full = pack_event(2, 500, evdev.EV_ABS, 0x01, 42)
        events, leftover = evdev.parse_events(full[:-5])
        self.assertEqual(events, [])
        events, leftover = evdev.parse_events(leftover + full[-5:])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].code, 0x01)
        self.assertEqual(leftover, b"")


class BitmapTests(unittest.TestCase):
    def test_decode_bitmap_lsb_first(self):
        data = bytes([0b00000101, 0b00000010])
        self.assertEqual(evdev.decode_bitmap(data), [0, 2, 9])

    def test_sysfs_bitmap_words_are_high_to_low(self):
        # Two 64-bit words: only bit 0 of the low word set -> code 0.
        text = "%x %x" % (0, 1)
        self.assertEqual(evdev.parse_sysfs_bitmap(text), [0])

    def test_sysfs_bitmap_high_word_maps_to_high_codes(self):
        width = evdev.BITS_PER_LONG
        text = "%x %x" % (1, 0)  # bit 0 of the first (most significant) word
        self.assertEqual(evdev.parse_sysfs_bitmap(text), [width])

    def test_sysfs_bitmap_real_gamepad_shape(self):
        # KEY bitmap of a 12-button USB pad: BTN_JOYSTICK..BTN_BASE6 (0x120-0x12b).
        value = 0
        for code in range(0x120, 0x12C):
            value |= 1 << code
        words = []
        remaining = value
        for _ in range(6):
            words.append("%x" % (remaining & ((1 << evdev.BITS_PER_LONG) - 1)))
            remaining >>= evdev.BITS_PER_LONG
        codes = evdev.parse_sysfs_bitmap(" ".join(reversed(words)))
        self.assertEqual(codes, list(range(0x120, 0x12C)))


class NamingTests(unittest.TestCase):
    def test_known_names(self):
        self.assertEqual(evdev.code_name(evdev.EV_KEY, 0x130), "BTN_SOUTH")
        self.assertEqual(evdev.code_name(evdev.EV_ABS, 0x00), "ABS_X")
        self.assertEqual(evdev.code_name(evdev.EV_ABS, 0x11), "ABS_HAT0Y")

    def test_unknown_code_still_has_a_name(self):
        # Nothing is hardcoded to fail: an unlisted code prints recognisably.
        self.assertEqual(evdev.code_name(evdev.EV_KEY, 0x2D1), "KEY_0x2d1")
        self.assertEqual(evdev.code_name(evdev.EV_ABS, 0x3E), "ABS_0x03e")

    def test_alias_label(self):
        self.assertIn("BTN_A", evdev.code_label(evdev.EV_KEY, 0x130))

    def test_resolve_code_by_name_number_and_alias(self):
        self.assertEqual(evdev.resolve_code(evdev.EV_KEY, "BTN_SOUTH"), 0x130)
        self.assertEqual(evdev.resolve_code(evdev.EV_KEY, "BTN_A"), 0x130)
        self.assertEqual(evdev.resolve_code(evdev.EV_ABS, "ABS_RX"), 0x03)
        self.assertEqual(evdev.resolve_code(evdev.EV_ABS, "0x11"), 0x11)
        self.assertEqual(evdev.resolve_code(evdev.EV_KEY, "304"), 304)

    def test_resolve_ev_type(self):
        self.assertEqual(evdev.resolve_ev_type("ABS"), evdev.EV_ABS)
        self.assertEqual(evdev.resolve_ev_type("EV_KEY"), evdev.EV_KEY)


class AbsInfoTests(unittest.TestCase):
    def test_centred_axis_normalizes_to_minus_one_to_one(self):
        info = evdev.AbsInfo(0, 0, -32768, 32767, 16, 0, 0)
        self.assertEqual(info.normalize(-32768), -1.0)
        self.assertAlmostEqual(info.normalize(32767), 1.0, places=4)
        self.assertAlmostEqual(info.normalize(0), 0.0, places=3)

    def test_trigger_normalizes_to_zero_to_one(self):
        info = evdev.AbsInfo(2, 0, 0, 255, 0, 0, 0)
        self.assertEqual(info.normalize(0), 0.0)
        self.assertEqual(info.normalize(255), 1.0)

    def test_hat_is_centred(self):
        info = evdev.AbsInfo(0x10, 0, -1, 1, 0, 0, 0)
        self.assertEqual(info.normalize(-1), -1.0)
        self.assertEqual(info.normalize(1), 1.0)


if __name__ == "__main__":
    unittest.main()
