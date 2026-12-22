"""Rules for every model, and the packets of the models taken from Sony's manuals.

The page numbers are those of 3-861-699-11 (M2MD) and 3-810-592-11 (PVM-20M7MDE). No test here
shows that a monitor accepts these packets. They show that the code follows the manual.
"""

import itertools
import unittest
from dataclasses import replace
from unittest.mock import patch

from example_model import PVMEXAMPLE
from pvm_serial import (
    Evidence, NegativeAcknowledgement, PictureControl, SafeModeError, ScanMode, TransportError, UncertainWriteError,
    UnexpectedResponse, UnsupportedOperation, UnsupportedValue, UnverifiedWrite, VerificationError, WhiteBalance,
    Write, SignalType, SyncMode, monitor as driver,
)
from pvm_serial.models import BUILT_IN, pvm_20m7mde as m7, pvm_m2md as m2
from pvm_serial.models.pvm_1953md import PVM1953MD
from pvm_serial.protocol import build_frame, parse_frame

KINDS = {*BUILT_IN.values(), PVMEXAMPLE}
ACK = b"\x04"


class Script:
    """A transport that answers from a list and keeps the requests. The clock doesn't wait."""

    def __init__(self, model, *replies):
        self.model = model
        self.replies = list(replies)
        self.requests = []
        self.rx = b""

    def open(self):
        pass

    def close(self):
        pass

    def write(self, raw):
        frame = parse_frame(raw)
        if (frame.destination, frame.source) != (self.model.monitor_address, self.model.controller_address):
            raise AssertionError("wrong addresses")
        self.requests.append(raw[4:-1])
        answer = self.replies.pop(0) if self.replies else b""
        if answer:
            self.rx += build_frame(self.model.controller_address, self.model.monitor_address, answer[0], answer[1:])

    def read(self, size, timeout):
        data, self.rx = self.rx[:size], self.rx[size:]
        return data


def connect(kind, *replies, harm=False, allow=None):
    transport = Script(kind.model, *replies)
    allow = kind.model.writes if allow is None else allow
    return kind(transport=transport, timeout=0.001, allow_unverified=allow, safe_mode=not harm).open(), transport


def calls(kind):
    """A valid call for each write that the model declares."""
    values = {
        "input": lambda m: m.set_input(next(iter(m.Input))), "tally": lambda m: m.set_tally(True),
        "scan": lambda m: m.set_scan_mode(ScanMode.UNDERSCAN),
        "picture": lambda m: m.set_picture(next(iter(m.model.picture)), 1),
        "rgb": lambda m: m.set_rgb_configuration(0x55),
        "rgb_a": lambda m: m.set_rgb_a_configuration(SignalType.RGB, SyncMode.INTERNAL),
        "preset_adjust": lambda m: m.adjust_preset(PictureControl.BRIGHTNESS, 1),
        "sub_control": lambda m: m.set_sub_control(PictureControl.BRIGHTNESS, 50),
        "v_hold": lambda m: m.set_v_hold(50), "landing": lambda m: m.set_landing(50),
        "white_balance": lambda m: m.set_white_balance(WhiteBalance.RED_GAIN, 10),
        "degauss": lambda m: m.degauss(), "erase": lambda m: m.erase(),
        "save": lambda m: m.save(m2.Saved.PRESET if kind is m2.PVMM2MD else m7.Saved.LANDING),
        "reset": lambda m: m.reset(*(() if kind is m2.PVMM2MD else (m7.Restored.LANDING,))),
    }
    return {name: values[name] for name in kind.model.writes}


class EveryModelTests(unittest.TestCase):
    def test_declarations(self):
        for kind in KINDS:
            with self.subTest(kind.__name__):
                model = kind.model
                self.assertIn(model.status, kind.__doc__)
                self.assertTrue(all(name.startswith("PVM-") for name in model.names))
                for entry in (*model.reads.values(), *model.writes.values()):
                    self.assertIsInstance(entry.evidence, Evidence)
                    self.assertTrue(entry.source)
                    if entry.evidence is Evidence.DOCUMENTED:
                        self.assertRegex(entry.source, r"^\d-\d{3}-\d{3}-\d\d, p\. \d")

    def test_an_unverified_write_sends_nothing_unless_it_is_allowed_by_name(self):
        for kind in KINDS:
            for name, call in calls(kind).items():
                with self.subTest(kind.__name__, write=name):
                    others = set(kind.model.writes) - {name}
                    monitor, transport = connect(kind, harm=True, allow=others)
                    if kind is PVM1953MD and name != "rgb":
                        continue
                    with self.assertRaises(UnverifiedWrite) as error:
                        call(monitor)
                    self.assertEqual(transport.requests, [])
                    self.assertEqual(error.exception.operation, name)
                    self.assertIn(repr(name), str(error.exception))
                    self.assertIn(kind.model.writes[name].warning, str(error.exception))

    def test_safe_mode_and_the_opt_in_are_separate(self):
        guarded = {}
        for kind in KINDS:
            for name, call in calls(kind).items():
                if not kind.model.writes[name].harmful:
                    continue
                guarded.setdefault(kind.model.name, set()).add(name)
                for harm, allowed in itertools.product((False, True), repeat=2):
                    with self.subTest(kind.__name__, write=name, safe_mode=not harm, allowed=allowed):
                        monitor, transport = connect(kind, harm=harm, allow={name} if allowed else ())
                        expected = SafeModeError if not harm else UnverifiedWrite if not allowed else None
                        if expected is None:
                            try:
                                call(monitor)
                            except (UncertainWriteError, driver.ResponseTimeout):
                                pass  # The script gives no answer. What counts is that it was sent.
                            self.assertTrue(transport.requests)
                        else:
                            with self.assertRaises(expected) as error:
                                call(monitor)
                            self.assertEqual(transport.requests, [])
                            self.assertIn(kind.model.writes[name].warning, str(error.exception))
        self.assertEqual(guarded, {
            "PVM-14M2MDU family": {"white_balance", "degauss", "save", "reset"},
            "PVM-20M7MDE": {"white_balance", "landing", "degauss", "save", "reset"},
            "PVM-EXAMPLE": {"erase"},
        })

    def test_a_verified_harmful_write_still_needs_safe_mode_off(self):
        write = Write(lambda: b"\x4e", Evidence.VERIFIED, "a capture", harmful=True, warning="It erases.")
        with patch.dict(PVMEXAMPLE.model.writes, erase=write):
            monitor, transport = connect(PVMEXAMPLE, ACK, allow=())
            with self.assertRaises(SafeModeError):
                monitor.erase()
            self.assertEqual(transport.requests, [])
            monitor.safe_mode = False
            monitor.erase()
            self.assertEqual(transport.requests, [b"\x4e"])

    def test_safe_mode_is_on_by_default_and_belongs_to_one_monitor(self):
        first, second = (PVMEXAMPLE(transport=Script(PVMEXAMPLE.model)) for _ in range(2))
        self.assertIs(first.safe_mode, True)
        first.safe_mode = False
        self.assertIs(second.safe_mode, True)
        self.assertIs(PVMEXAMPLE(transport=Script(PVMEXAMPLE.model)).safe_mode, True)
        for value in (0, 1, None, "off"):
            with self.assertRaises(TypeError):
                first.safe_mode = value
            with self.assertRaises(TypeError):
                PVMEXAMPLE(transport=Script(PVMEXAMPLE.model), safe_mode=value)
        self.assertIs(first.safe_mode, False)

    def test_a_harmful_write_needs_a_reason(self):
        with self.assertRaises(ValueError):
            Write(lambda: b"\x4e", Evidence.DOCUMENTED, "p. 1", harmful=True)

    def test_one_verified_operation_does_not_make_a_model_verified(self):
        model = PVMEXAMPLE.model
        read = replace(model.reads["input"], evidence=Evidence.VERIFIED)
        self.assertEqual(replace(model, reads={"input": read}).status, "Partly verified on hardware")

    def test_opt_in_names_are_checked(self):
        for names, error in ((("everything",), ValueError), (("*",), ValueError), ("input", TypeError)):
            with self.assertRaises(error):
                PVMEXAMPLE(transport=Script(PVMEXAMPLE.model), allow_unverified=names)

    def test_inquire_sends_declared_inquiries_only(self):
        writes = [bytes((command, *data)) for command in range(0x20, 0x60) for data in ((), (0x01,), (0x31,), (0x82, 0, 0))]
        replies = [bytes((command,)) for command in (0x04, 0x05, *range(0x70, 0x80))]
        others = [b"", b"\x00", b"\x60\x01\x00", b"\x60\x02", b"\x63", b"\x6f", b"\x6d", b"\xff"]
        for kind in KINDS:
            for harm in (False, True):
                monitor, transport = connect(kind, harm=harm)
                with self.subTest(kind.__name__, safe_mode=not harm):
                    for request in (*writes, *replies, *others):
                        with self.assertRaises(UnsupportedValue):
                            monitor.inquire(request)
                    for request in ("60 01", 0x6E, None, bytearray(b"\x6e")):
                        with self.assertRaises(TypeError):
                            monitor.inquire(request)
                    self.assertEqual(transport.requests, [])
            for request in kind.model.inquiries:
                self.assertIn(request[0], range(0x60, 0x70))
                monitor, transport = connect(kind, bytes((request[0] + 0x10, 0x55)))
                self.assertEqual(monitor.inquire(request).value.data, b"\x55")
                self.assertEqual(transport.requests, [request])

    def test_undeclared_operations(self):
        monitor, transport = connect(PVMEXAMPLE)
        for call in (lambda: monitor.get_switches(), lambda: monitor.set_tally(True), lambda: monitor.set_brightness(0),
                     lambda: monitor.get_rgb_configuration(), lambda: monitor.set_rgb_configuration(0x55),
                     lambda: monitor.set_scan_mode(ScanMode.NORMAL), lambda: monitor.get_scan_mode()):
            with self.assertRaises(UnsupportedOperation):
                call()
        self.assertEqual(transport.requests, [])
        monitor, _ = connect(PVMEXAMPLE, b"\x70\x02")
        status = monitor.get_status()
        self.assertEqual((status.remote, status.input.value.selected.name, status.switches), (None, "RGB", None))


class SiblingTests(unittest.TestCase):
    def test_everything_is_assumed(self):
        for name in ("PVM-1353MD", "PVM-2053MD"):
            kind = BUILT_IN[name]
            self.assertEqual(kind.model.status, "Assumed from a similar model, untested")
            self.assertEqual(kind.capabilities.model, f"Sony {name}")
            entries = (*kind.model.reads.values(), *kind.model.writes.values())
            self.assertEqual({entry.evidence for entry in entries}, {Evidence.UNKNOWN})
            self.assertEqual(kind.model.inquiries, PVM1953MD.model.inquiries)
            monitor, transport = connect(kind, allow=())
            for value in (0x65, 0x69, 0x6A):
                with self.assertRaises(UnverifiedWrite):
                    monitor.set_rgb_configuration(value)
            self.assertEqual(transport.requests, [])
        self.assertEqual(PVM1953MD.model.status, "Verified on hardware")


class PacketTests(unittest.TestCase):
    """One call, the monitor's replies, and the requests that the manual calls for."""

    def check(self, kind, replies, requests, call, value=None, **options):
        monitor, transport = connect(kind, *(bytes.fromhex(reply) for reply in replies), **options)
        result = call(monitor)
        self.assertEqual([request.hex(" ").upper() for request in transport.requests], requests)
        if value is not None:
            observed = getattr(result, "serially_reported", result)
            self.assertEqual(observed.value, value)
        return result

    def test_m2md_reads(self):
        kind = m2.PVMM2MD
        status = self.check(kind, ["70 01 9F 60"], ["60 01"], lambda m: m.get_input()).value  # p. 6, 13
        self.assertEqual((status.selected, status.code), (m2.Input.SPLIT, 0x80))
        for reply, mode in {"7E 12": m2.RemoteMode.REMOTE, "7E 22": m2.RemoteMode.LOCAL, "7E 32": None}.items():
            status = self.check(kind, [reply], ["6E"], lambda m: m.get_remote_status()).value  # p. 13, 15
            self.assertEqual(status.mode, mode)
        switches = self.check(kind, ["7D 80 F8"], ["6D 80"], lambda m: m.get_switches()).value  # p. 13-15
        self.assertEqual((switches.tally, switches.scan_mode), (True, ScanMode.NORMAL))
        rgb = self.check(kind, ["7D 10 95"], ["6D 10"], lambda m: m.get_rgb_configuration()).value  # p. 8
        self.assertEqual((rgb.b.signal.name, rgb.b.sync.name, rgb.a.signal.name, rgb.a.sync.name),
                         ("COMPONENT", "INTERNAL", "RGB", "INTERNAL"))
        preset = self.check(kind, ["72 01 01 00 02 00 03 00 04 00 05 00 0F F0"], ["62 01"],
                            lambda m: m.get_picture_settings()).value  # p. 9, 12, 14
        self.assertEqual({control.value: value.steps for control, value in preset.items()},
                         {"chroma": 16, "phase": 32, "brightness": 48, "aperture": 64, "contrast": 80, "volume": 255})
        self.check(kind, ["7B 01 02 03 04"], ["6B"], lambda m: m.get_sub_controls(), {
            PictureControl.BRIGHTNESS: 1, PictureControl.CHROMA: 2, PictureControl.PHASE: 3,
            PictureControl.CONTRAST: 4})  # p. 14
        balance = self.check(kind, ["71 84 00 04 00 08 00 0C 00 10 00 14 0F FC"], ["61 04"],
                             lambda m: m.get_white_balance()).value  # p. 8-9, 14
        self.assertIs(balance.low_range, True)
        self.assertEqual({item.name: value for item, value in balance.values.items()}, {
            "RED_GAIN": 1, "GREEN_GAIN": 2, "BLUE_GAIN": 3, "RED_BIAS": 4, "GREEN_BIAS": 5, "BLUE_BIAS": 1023})
        self.check(kind, ["7C 80"], ["6C"], lambda m: m.get_v_hold(), 128)  # p. 13-14

    def test_m2md_writes(self):
        kind = m2.PVMM2MD
        for selected, code in zip(m2.Input, ("00", "20", "40", "60", "80"), strict=True):  # p. 6
            self.check(kind, ["04", f"70 01 {code} 00"], [f"21 80 {code} 00", "60 01"],
                       lambda m: m.set_input(selected), selected)
        self.check(kind, ["04", "7D 80 08"], ["29 35", "6D 80"], lambda m: m.set_tally(True), True)  # p. 7
        self.check(kind, ["04", "7D 80 00", "04", "7D 80 04"], ["2A 33", "6D 80", "29 36", "6D 80"],
                   lambda m: m.set_scan_mode(ScanMode.OVERSCAN), ScanMode.OVERSCAN)  # p. 7
        self.check(kind, ["04", "7D 10 A5"], ["2F A5", "6D 10"], lambda m: m.set_rgb_configuration(0xA5), 0xA5)  # p. 8
        self.check(kind, ["04", "72 01 08 00 08 00 0F F0 00 00 08 00 00 00"], ["41 01 04 0F F0", "62 01"],
                   lambda m: m.set_brightness(255), 255)  # p. 9
        adjusted = self.check(kind, ["04"], ["47 04 00 FE"],
                              lambda m: m.adjust_preset(PictureControl.BRIGHTNESS, -2))  # p. 10-11
        self.assertIsNone(adjusted.serially_reported)
        self.check(kind, ["04", "7B 32 32 32 64"], ["4C 10 64", "6B"],
                   lambda m: m.set_sub_control(PictureControl.CONTRAST, 100), 100)  # p. 11
        self.check(kind, ["04", "7C 90"], ["4D 90", "6C"], lambda m: m.set_v_hold(144), 144)  # p. 11
        for first, sent in (("44", "44"), ("84", "84")):  # p. 8-9, in the range that the monitor reports
            block = first + " 00 00 00 00 0A 58 00 00 00 00 00 00"
            self.check(kind, ["71 " + block, "04", "71 " + block], ["61 04", f"40 {sent} 04 0A 58", "61 04"],
                       lambda m: m.set_white_balance(WhiteBalance.BLUE_GAIN, 0xA58 >> 2), 0xA58 >> 2, harm=True)
        with self.assertRaises(UnsupportedValue):
            self.check(kind, ["71 04" + " 00" * 12], ["61 04"],
                       lambda m: m.set_white_balance(WhiteBalance.BLUE_GAIN, 1), harm=True)
        self.check(kind, ["04"], ["29 31"], lambda m: m.degauss(), harm=True)  # p. 7
        self.check(kind, ["04"], ["45 02 00 03"],
                   lambda m: m.save(m2.Saved.SELECTABLE, m2.Saved.WHITE_BALANCE), harm=True)  # p. 10
        self.check(kind, ["04"], ["45 02 80 02 E8"], lambda m: m.save(
            m2.Saved.WHITE_BALANCE, m2.Saved.V_HOLD, m2.Saved.SUB_CONTROL, m2.Saved.PRESET, m2.Saved.SPLIT_PHASE),
            harm=True)
        self.check(kind, ["04"], ["45 02 80 00 10"], lambda m: m.save(m2.Saved.CHROMA_SETUP), harm=True)
        self.check(kind, ["04"], ["4E 1F 77 9F 17"], lambda m: m.reset(), harm=True)  # p. 11-12

    def test_m7_reads(self):
        kind = m7.PVM20M7MDE
        self.assertEqual(kind.model.monitor_address, 0x02)  # p. 4
        status = self.check(kind, ["70 7D 60"], ["60"], lambda m: m.get_input()).value  # p. 6, 11
        self.assertEqual((status.selected, status.code), (m7.Input.RGB_B, 0x60))
        for reply, mode in {"70 7C 00": ScanMode.NORMAL, "70 1D 00": ScanMode.UNDERSCAN, "70 02 00": None}.items():
            self.assertEqual(self.check(kind, [reply], ["60"], lambda m: m.get_scan_mode()).value, mode)
        for reply, mode in {"7E 12": m7.RemoteMode.REMOTE, "7E 22": m7.RemoteMode.LOCAL,
                            "7E 32": m7.RemoteMode.REMOTE_AND_LOCAL, "7E 02": None}.items():  # p. 12
            self.assertEqual(self.check(kind, [reply], ["6E"], lambda m: m.get_remote_status()).value.mode, mode)
        self.check(kind, ["7D 10 55"], ["6D 10"], lambda m: m.get_rgb_configuration())  # p. 7, 10-11
        picture = self.check(kind, ["7B 9D 01 02 03 04 05"], ["6B 9D"],
                             lambda m: m.get_picture_settings()).value  # p. 10-11
        self.assertEqual({control.value: value.steps for control, value in picture.items()},
                         {"chroma": 1, "brightness": 2, "aperture": 3, "contrast": 4, "volume": 5})
        self.check(kind, ["71 04 01 02 03 04 05 06"], ["61 04"], lambda m: m.get_white_balance(),
                   dict(zip(WhiteBalance, range(1, 7))))  # p. 11
        self.check(kind, ["7C 32"], ["6C"], lambda m: m.get_landing(), 50)

    def test_m7_writes(self):
        kind = m7.PVM20M7MDE
        for selected, code in zip(m7.Input, ("00", "20", "40", "60"), strict=True):  # p. 6
            self.check(kind, ["04", f"70 {code} 00"], [f"21 80 {code} 00", "60"],
                       lambda m: m.set_input(selected), selected)
        self.check(kind, ["04", "70 61 00"], ["21 10 01 00", "60"],
                   lambda m: m.set_scan_mode(ScanMode.UNDERSCAN), ScanMode.UNDERSCAN)  # p. 6
        self.check(kind, ["04", "70 60 00"], ["21 10 00 00", "60"],
                   lambda m: m.set_scan_mode(ScanMode.NORMAL), ScanMode.NORMAL)
        with self.assertRaises(UnsupportedOperation):
            self.check(kind, [], [], lambda m: m.set_scan_mode(ScanMode.OVERSCAN))
        with self.assertRaises(UnsupportedOperation):
            self.check(kind, [], [], lambda m: m.set_phase(1))
        tally = self.check(kind, ["04"], ["2A 35"], lambda m: m.set_tally(False))  # p. 7. Not guarded.
        self.assertEqual((tally.requested, tally.serially_reported, tally.acknowledgements_complete),
                         (False, None, True))
        self.check(kind, ["04", "7D 10 69"], ["2F 69", "6D 10"], lambda m: m.set_rgb_configuration(0x69), 0x69)
        self.check(kind, ["04", "7B 9D 32 32 00 32 64"], ["4C 80 64", "6B 9D"], lambda m: m.set_volume(100), 100)  # p. 9
        self.check(kind, ["04", "71 04 00 00 00 00 00 FF"], ["40 04 40 FF", "61 04"],
                   lambda m: m.set_white_balance(WhiteBalance.BLUE_BIAS, 255), 255, harm=True)  # p. 8
        self.check(kind, ["04", "7C 32"], ["4D 32", "6C"], lambda m: m.set_landing(50), 50, harm=True)  # p. 9
        self.check(kind, ["04"], ["29 31"], lambda m: m.degauss(), harm=True)  # p. 6
        self.check(kind, ["04"], ["45 04 09"], lambda m: m.save(*m7.Saved), harm=True)  # p. 8
        self.check(kind, ["04"], ["4E 0F 77 9D"], lambda m: m.reset(*m7.Restored), harm=True)  # p. 9-10
        self.check(kind, ["04"], ["4E 02 77 00"], lambda m: m.reset(m7.Restored.WHITE_BALANCE_USER_1), harm=True)
        self.check(kind, ["04"], ["4E 0C 00 9D"],
                   lambda m: m.reset(m7.Restored.SUB_CONTROL, m7.Restored.LANDING), harm=True)

    def test_limits_and_types(self):
        cases = [(m2.PVMM2MD, call) for call in (
            lambda m: m.set_brightness(256), lambda m: m.set_brightness(-1), lambda m: m.set_brightness(True),
            lambda m: m.set_sub_control(PictureControl.CHROMA, 101), lambda m: m.set_v_hold(256),
            lambda m: m.set_white_balance(WhiteBalance.RED_GAIN, 1024),
            lambda m: m.adjust_preset(PictureControl.CHROMA, 0), lambda m: m.adjust_preset(PictureControl.CHROMA, 128),
        )] + [(m7.PVM20M7MDE, call) for call in (
            lambda m: m.set_brightness(101), lambda m: m.set_landing(101), lambda m: m.set_landing(-1),
            lambda m: m.set_white_balance(WhiteBalance.RED_GAIN, 256),
        )]
        for kind, call in cases:
            monitor, transport = connect(kind, harm=True)
            with self.assertRaises(UnsupportedValue):
                call(monitor)
            self.assertEqual(transport.requests, [])
        for kind, call, error in (
            (m2.PVMM2MD, lambda m: m.set_sub_control(PictureControl.VOLUME, 1), UnsupportedOperation),
            (m2.PVMM2MD, lambda m: m.set_input(m7.Input.LINE_A), TypeError),
            (m2.PVMM2MD, lambda m: m.save(), ValueError), (m2.PVMM2MD, lambda m: m.save(0x45), TypeError),
            (m7.PVM20M7MDE, lambda m: m.reset(), ValueError), (m7.PVM20M7MDE, lambda m: m.reset(1), TypeError),
            (m7.PVM20M7MDE, lambda m: m.reset(m7.Saved.LANDING), TypeError),
        ):
            monitor, transport = connect(kind, harm=True)
            with self.assertRaises(error):
                call(monitor)
            self.assertEqual(transport.requests, [])

    def test_unclear_items_are_unknown(self):
        reads, writes = m2.MODEL.reads, m2.MODEL.writes
        self.assertEqual([name for name, read in reads.items() if read.evidence is Evidence.UNKNOWN],
                         ["remote", "picture"])
        self.assertIs(writes["preset_adjust"].evidence, Evidence.UNKNOWN)
        self.assertEqual([control.value for control in PictureControl
                          if writes["picture"].evidence_for(control) is Evidence.UNKNOWN], ["aperture", "contrast"])
        self.assertIs(writes["rgb"].evidence_for(0x00), Evidence.UNKNOWN)
        self.assertEqual({item.name for item in m7.Saved}, {"SUB_CONTROL", "LANDING"})

    def test_failures(self):
        kind = m7.PVM20M7MDE
        for replies, error in (((), UncertainWriteError), ((b"\x05\x00",), NegativeAcknowledgement)):
            monitor, transport = connect(kind, *replies)
            with self.assertRaises(error):
                monitor.set_tally(True)
            self.assertEqual(len(transport.requests), 1)
        monitor, _ = connect(kind, ACK, b"\x7b\x9d\x01\x02\x03\x04\x05")
        with self.assertRaises(VerificationError):
            monitor.set_volume(9)
        monitor, _ = connect(kind, b"\x70\x00")
        with self.assertRaises(UnexpectedResponse):
            monitor.get_input()
        monitor, transport = connect(kind)
        monitor.close()
        with self.assertRaises(TransportError):
            monitor.set_tally(True)
        self.assertEqual(transport.requests, [])

    def test_pauses(self):
        now = [100.0]
        slept = []

        def sleep(seconds):
            slept.append(round(seconds, 3))
            now[0] += seconds

        def tick():
            now[0] += 0.0001
            return now[0]

        with patch.object(driver, "monotonic", tick), patch.object(driver, "sleep", sleep):
            monitor, _ = connect(m2.PVMM2MD, b"\x05\x01", b"\x7c\x01", b"\x7c\x01", ACK, b"\x7c\x01", harm=True)
            with self.assertRaises(NegativeAcknowledgement):
                monitor.get_v_hold()
            self.assertEqual(slept, [])
            monitor.get_v_hold()  # More than 10 ms after a NAK (p. 3).
            monitor.get_v_hold()
            self.assertEqual(slept, [0.02])
            monitor.save(m2.Saved.V_HOLD)
            monitor.get_v_hold()  # About ten seconds after a save (p. 10).
            self.assertEqual(slept, [0.02, 10.0])


if __name__ == "__main__":
    unittest.main()
