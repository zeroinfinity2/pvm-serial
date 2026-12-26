"""The guided test on pretend monitors: every failure, at every packet and every question."""

import contextlib
import importlib.util
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pvm_serial import PictureControl, PictureLimits, TransportError, cli, guide_terminal, probe
from pvm_serial import guide as steps
from pvm_serial import monitor as driver
from pvm_serial.common import PICTURE_BITS
from pvm_serial.guide import Gate, GateClosed, Guide
from pvm_serial.models import BUILT_IN
from pvm_serial.protocol import build_frame, parse_frame

PORT = "/dev/cu.usbserial-SN12345"
SWITCHES = {0x33: 0x02, 0x35: 0x08, 0x36: 0x04}
FAMILIES = {"PVM-1953MD": "PVM-1953MD", "PVM-1353MD": "PVM-1953MD", "PVM-20M2MDE": "PVM-14M2MDU",
            "PVM-20M7MDE": "PVM-20M7MDE"}
FORBIDDEN = (0x31, 0x40, 0x45, 0x4D, 0x4E)  # Degauss's selector, white balance, save, landing or V hold, reset.


class Clock:
    """Simulated time, so that a slow computer can't look like a silent monitor."""

    now = 0.0

    @classmethod
    def wait(cls, seconds):
        cls.now += seconds


class Pretend:
    """A monitor of one family that keeps its state, and can fail at one packet."""

    def __init__(self, family="PVM-1953MD", *, fail_at=None, fault="", remote=None):
        self.family = family
        self.address = 2 if family == "PVM-20M7MDE" else 1
        self.input, self.flags, self.rgb, self.under = 0x60, 0, 0x69, 0
        self.picture = ({control: 50 for control in PictureControl} if family != "PVM-1953MD"
                        else dict.fromkeys(PictureControl, 0))
        self.picture[PictureControl.VOLUME] = 5 if family != "PVM-1953MD" else 0
        self.volumes = []  # Every volume that a command set.
        self.between = None  # The control whose value lies between two steps.
        self.remote = remote or 0x12
        self.fail_at, self.fault = fail_at, fault
        self.requests, self.rx, self.opened, self.used = [], b"", False, []
        self.on_write = None

    @property
    def state(self):
        return {"input": self.input, "scan": (self.flags & 6, self.under), "tally": self.flags & 8,
                "rgb": self.rgb, **{control.value: value for control, value in self.picture.items()}}

    def open(self):
        if self.fault == "closed":
            raise TransportError(f"Could not open {PORT}")
        self.opened = True

    def close(self):
        self.opened = False

    def flush(self):
        self.rx = b""

    def read(self, size, timeout):
        if not self.rx:
            Clock.wait(timeout)
        data, self.rx = self.rx[:size], self.rx[size:]
        return data

    def write(self, raw):
        if not self.opened:
            raise AssertionError("Sent after the port was closed")
        frame = parse_frame(raw)
        request = raw[4:-1]
        number = len(self.requests)
        self.requests.append(request)
        if self.on_write:
            self.on_write(number)
        fault = self.fault if number == self.fail_at else ""
        if fault == "lost":
            raise TransportError(f"{PORT} is gone")
        if frame.destination != self.address:
            return
        change = request[0] < 0x60
        if fault == "ignored" and change:  # It says yes, and does nothing.
            answer = b"\x04"
        else:
            answer = b"\x05\x01" if fault == "refused" else self.respond(request)
        reply = build_frame(0x41, self.address, answer[0], answer[1:])
        if fault == "wrong":
            reply = build_frame(0x41, self.address, 0x7F, b"\x00")
        if fault == "garbled":
            reply = reply[:-1] + bytes((reply[-1] ^ 1,))
        if fault != "silent":
            self.rx += reply
        if fault == "interrupted":
            raise KeyboardInterrupt

    def respond(self, request):
        command, data = request[0], request[1:]
        m7, m2 = self.family == "PVM-20M7MDE", self.family == "PVM-14M2MDU"
        if m7 and self.remote == 0x22 and command != 0x6E:
            return b"\x05\x00"
        sub = (PictureControl.CHROMA, PictureControl.BRIGHTNESS, PictureControl.APERTURE, PictureControl.CONTRAST,
               PictureControl.VOLUME)
        if m7:
            fixed = {b"\x60": bytes((0x70, self.input | self.under, 0)), b"\x61\x04": b"\x71\x04" + bytes(6),
                     b"\x6c": b"\x7c\x32",
                     b"\x6b\x9d": b"\x7b\x9d" + bytes(self.picture[control] for control in sub)}
        else:
            shift, neutral = 4, dict.fromkeys(PictureControl, 0)
            if not m2:
                neutral = {control: 0 if control in (PictureControl.APERTURE, PictureControl.VOLUME) else 0x800
                           for control in PictureControl}
            words = b"".join((neutral[control] + (self.picture[control] << shift) + (control is self.between))
                             .to_bytes(2, "big")
                             for control in PictureControl)
            fixed = {b"\x60\x01": bytes((0x70, 1, self.input)) + bytes(1 if m2 else 13),
                     b"\x6d\x80": bytes((0x7D, 0x80, self.flags)), b"\x62\x01": b"\x72\x01" + words,
                     b"\x61\x04": b"\x71\x44" + bytes(12), b"\x6b": b"\x7b2222", b"\x6b\x95": b"\x7b2222",
                     b"\x6c": b"\x7c\x80", b"\x60\x03": b"\x70\x01" + bytes(14), b"\x60\xff": b"\x70\x41" + bytes(14),
                     b"\x6d\x11": b"\x7d\x11\x11\x69", b"\x6d\xff": b"\x7d\x9f" + bytes(5)}
        fixed |= {b"\x6e": bytes((0x7E, self.remote)), b"\x6d\x10": bytes((0x7D, 0x10, self.rgb))}
        if request in fixed:
            return fixed[request]
        control = next((c for c, bit in PICTURE_BITS.items() if len(data) > 1 and bit == data[command == 0x41]), None)
        if command == 0x21 and data[0] == 0x80:
            self.input = data[1]
        elif command == 0x21 and data[0] == 0x10 and m7:
            self.under = data[1]
        elif command in (0x29, 0x2A):
            mask = SWITCHES[data[0]]
            self.flags = self.flags | mask if command == 0x29 else self.flags & ~mask
        elif command == 0x2F:
            self.rgb = data[0]
        elif command == 0x47 and self.family == "PVM-1953MD":
            delta = int.from_bytes(data[1:], "big")
            self.picture[control] += (delta - 0x1000 if delta >= 0x800 else delta) // 16
        elif command == 0x41 and m2:
            self.picture[control] = int.from_bytes(data[2:], "big") >> 4
        elif command == 0x4C and m7:
            self.picture[control] = data[1]
        else:
            raise AssertionError(f"Undeclared request {request.hex(' ')}")
        if control is PictureControl.VOLUME and command in (0x41, 0x47, 0x4C):
            self.volumes.append(self.picture[control])
        return b"\x04"


ANSWERS = {
    "goal": "listed", "port": PORT, "menu": "both", "settings": "yes", "seen": "changed", "restored": "yes",
    "lamp": "no", "report": "save", "describe": "It went green", "name": "PVM-9999MD", "match": "go",
    "difference": "The input", "go-on": "go",
}


def drive(guide, answers=None, *, interrupt_at=None):
    """Answer every step, and return them. `answers` has a value, or a list to use up, for each kind."""
    answers = {**ANSWERS, **{kind: list(value) if isinstance(value, list) else value
                             for kind, value in (answers or {}).items()}}
    run, answer, shown, stop, asked = guide.steps(), None, [], False, 0
    while True:
        try:
            step = run.throw(KeyboardInterrupt()) if stop else run.send(answer)
        except StopIteration:
            return shown
        stop = False
        shown.append(step)
        guide_terminal.SCREENS[step.kind](step.data)
        for choice in step.choices:
            guide_terminal._label(step, choice)
        if len(shown) > 400:
            raise AssertionError("The guide doesn't end")
        if step.asks:
            stop = asked == interrupt_at
            asked += 1
        value = answers.get(step.kind)
        if isinstance(value, list):
            value = value.pop(0) if value else None
        if value is None:
            value = {"yes": "yes", "pick": step.choices, "text": "", "choose": "quit"}.get(step.asks)
        if step.asks == "choose" and value not in step.choices:
            raise AssertionError(f"{step.kind} doesn't offer {value}")
        answer = value


def start(monitor, name="PVM-1953MD", port=PORT):
    return Guide(name, port, connect=lambda *settings: monitor, ports=lambda: [(PORT, "USB serial")])


def kinds(shown):
    return [step.kind for step in shown]


def step(shown, kind):
    return next(item for item in shown if item.kind == kind)


class GuideTests(unittest.TestCase):
    def setUp(self):
        for target, name, value in (
            (driver, "monotonic", lambda: Clock.now), (probe, "monotonic", lambda: Clock.now),
            (steps, "monotonic", lambda: Clock.now), (driver, "sleep", Clock.wait), (probe, "sleep", Clock.wait),
        ):
            item = patch.object(target, name, value)
            item.start()
            self.addCleanup(item.stop)


class ListedModelTests(GuideTests):
    def test_a_full_run_on_every_family(self):
        for name, family in FAMILIES.items():
            with self.subTest(name):
                monitor = Pretend(family)
                before = monitor.state
                guide = start(monitor, name)
                shown = drive(guide)
                self.assertEqual(kinds(shown)[-1], "saved")
                self.assertEqual((guide.report["ended"], monitor.state, monitor.opened), ("finished", before, False))
                tests = guide.report["tests"]
                self.assertEqual({test["result"] for test in tests}, {"finished"})
                self.assertEqual({test["control"] for test in tests}, set(steps.CONTROLS))
                self.assertEqual(guide.report["model"], name)
                for request in monitor.requests:
                    self.assertFalse(request[0] in FORBIDDEN or request[:2] == b"\x29\x31", request.hex(" "))
                for test in tests:
                    used = [guide.report["packets"][number]["tx"] for number in test["change_packets"]]
                    self.assertTrue(used)

    def test_the_1953md_plan(self):
        shown = drive(start(Pretend()))
        tests = step(shown, "tests").data["tests"]
        self.assertEqual([(test.control, test.words(test.old), test.item or test.words(test.new)[:2])
                          for test in tests], [
            ("input", "RGB B", "LINE A"), ("input", "RGB B", "LINE B"), ("input", "RGB B", "RGB A"),
            ("scan", "normal", "overscan"), ("scan", "normal", "underscan"), ("tally", "off", "on"),
            ("rgb", "69 (A: component, internal sync; B: RGB, external sync)", "65"),
            ("picture", "0", "chroma"), ("picture", "0", "phase"), ("picture", "0", "brightness"),
            ("picture", "0", "aperture"), ("picture", "0", "contrast"), ("picture", "0", "volume")])
        self.assertEqual({test.evidence for test in tests}, {"verified"})

    def test_what_the_screen_shows_is_what_is_sent(self):
        for name, family in FAMILIES.items():
            with self.subTest(name):
                monitor = Pretend(family)
                for control in (PictureControl.CHROMA, PictureControl.BRIGHTNESS):  # On the 1953MD both cross zero.
                    monitor.picture[control] = 30
                shown = drive(start(monitor, name))
                promised = [raw[4:-1] for item in shown if item.kind == "test"
                            for raw in (*item.data["test"].change, *item.data["test"].back)]
                self.assertEqual([request for request in monitor.requests if request[0] < 0x60], promised)

    def test_every_write_needs_yes(self):
        for name, family in FAMILIES.items():
            monitor = Pretend(family)
            guide = start(monitor, name)
            shown = drive(guide, {"test": "no"})
            self.assertIn("test", kinds(shown))
            self.assertEqual([request for request in monitor.requests if request[0] < 0x60], [])
            self.assertEqual(guide.report["tests"], [])
        monitor = Pretend()
        drive(start(monitor), {"inquiries": "no"})
        self.assertEqual(monitor.requests, [])

    def test_a_write_is_allowed_by_name_for_one_operation(self):
        monitor = Pretend("PVM-20M7MDE")
        guide = start(monitor, "PVM-20M7MDE")
        allowed, run = [], guide.steps()
        monitor.on_write = lambda number: allowed.append(
            (monitor.requests[-1][0] < 0x60, set(guide._monitor.allow_unverified), guide._monitor.safe_mode))
        answer = None
        with contextlib.suppress(StopIteration):
            while True:
                item = run.send(answer)
                if guide._monitor is not None:
                    self.assertEqual(guide._monitor.allow_unverified, frozenset())
                answer = {**ANSWERS, "tests": item.choices, "inquiries": "yes", "test": "yes"}.get(item.kind, "")
        self.assertTrue(all(safe for _, _, safe in allowed))
        self.assertEqual({len(names) for write, names, _ in allowed if write}, {1})

    def test_a_setting_that_cannot_be_put_back_is_skipped(self):
        monitor = Pretend()
        monitor.picture[PictureControl.CHROMA] = 200
        monitor.input, monitor.flags, monitor.rgb = 0x13, 6, 0x0F
        guide = start(monitor)
        drive(guide)
        self.assertEqual({tuple(item) for item in guide.report["skipped"]}, {
            ("input", "unknown"), ("scan", "unknown"), ("rgb", "unknown"), ("chroma", "outside")})
        self.assertEqual({test["control"] for test in guide.report["tests"]}, {"tally", "picture"})

    def test_only_the_chosen_controls_run(self):
        monitor = Pretend()
        guide = start(monitor)
        drive(guide, {"tests": ("tally",)})
        self.assertEqual([test["control"] for test in guide.report["tests"]], ["tally"])

    def test_front_panel_use_between_the_tests(self):
        monitor = Pretend()

        def by_hand(number):
            if monitor.requests[number] == bytes.fromhex("2A 35"):  # After the tally test.
                monitor.picture[PictureControl.CHROMA] = 200
                monitor.rgb = 0x65
        monitor.on_write = by_hand
        guide = start(monitor)
        shown = drive(guide)
        self.assertEqual((monitor.rgb, monitor.picture[PictureControl.CHROMA]), (0x65, 200))
        self.assertIn("moved", kinds(shown))
        self.assertEqual(guide.report["ended"], "finished")

    def test_front_panel_use_during_a_relative_test(self):
        monitor = Pretend()
        guide = start(monitor)
        run, answer = guide.steps(), None
        with contextlib.suppress(StopIteration):
            while True:
                item = run.send(answer)
                if item.kind == "seen":
                    monitor.picture[PictureControl.BRIGHTNESS] = -7
                    sent = len(monitor.requests)
                if item.kind == "stopped":
                    self.assertEqual((item.data["reason"], item.data["test"].old), ("changed", 0))
                    self.assertEqual({request[0] for request in monitor.requests[sent:]}, {0x62})
                answer = {**ANSWERS, "tests": ("picture",), "inquiries": "yes",
                          "test": "yes" if item.kind == "test" and item.data["test"].item == "brightness" else "no",
                          }.get(item.kind, "")
        self.assertEqual(monitor.picture[PictureControl.BRIGHTNESS], -7)

    def test_the_tally_that_cannot_be_read(self):
        for lit, sent in (("no", ["2935", "2a35"]), ("yes", ["2a35", "2935"]), ("unsure", [])):
            monitor = Pretend("PVM-20M7MDE")
            drive(start(monitor, "PVM-20M7MDE"), {"tests": ("tally",), "lamp": lit})
            self.assertEqual([request.hex() for request in monitor.requests if request[0] < 0x60], sent)

    def test_picture_targets_are_visible_and_inside_the_limits_of_the_model(self):
        for kind in dict.fromkeys(BUILT_IN.values()):
            for limits in kind.model.picture.values():
                for current in range(limits.minimum, limits.maximum + 1):
                    target = steps._picture_target(current, limits)
                    self.assertTrue(limits.minimum <= target <= limits.maximum)
                    self.assertEqual(abs(target - current), (limits.maximum - limits.minimum) // 5)
        for current in (0, 1):  # The smallest range that a model can declare.
            self.assertEqual(steps._picture_target(current, PictureLimits(0, 1, 1)), 1 - current)

    def test_volume_targets(self):
        for limits, cap, step_ in ((PictureLimits(0, 255, 127), 10, 5), (PictureLimits(0, 100, None), 10, 5),
                                   (PictureLimits(-60, 0, 1), -54, 5), (PictureLimits(0, 30, 1), 3, 3)):
            for current in range(limits.minimum, limits.maximum + 1):
                target = steps._volume_target(current, limits)
                self.assertEqual(target is None, current > cap)
                if target is not None:
                    self.assertTrue(limits.minimum <= target <= cap and 0 < abs(target - current) <= step_)
        self.assertIsNone(steps._volume_target(0, PictureLimits(0, 1, 1)))

    def test_rgb_targets(self):
        self.assertEqual([steps._rgb_target(raw, frozenset((0x65, 0x69, 0x6A))) for raw in (0x65, 0x69, 0x6A)],
                         [0x69, 0x65, 0x69])


class VolumeTests(GuideTests):
    def run_picture(self, monitor, name, answers=None):
        guide = start(monitor, name)
        return guide, drive(guide, {"tests": ("picture",), "no-reply": ["address"], **(answers or {})})

    def test_it_is_never_loud_and_is_put_back(self):
        for name, family in (*FAMILIES.items(), (None, "PVM-1953MD"), (None, "PVM-14M2MDU"), (None, "PVM-20M7MDE")):
            for volume in (0, 1, 5, 6, 10, 11, 50, 100, *(() if family == "PVM-20M7MDE" else (101, 200, 255))):
                with self.subTest(name=name, family=family, volume=volume):
                    monitor = Pretend(family)
                    monitor.picture[PictureControl.VOLUME] = volume
                    before = monitor.state
                    guide, shown = self.run_picture(monitor, name, {} if name else {"goal": "unlisted"})
                    self.assertEqual((guide.report["ended"], monitor.state), ("finished", before))
                    if volume > steps.VOLUME_CAP:
                        self.assertEqual(monitor.volumes, [])
                        self.assertIn(["volume", "loud"], guide.report["skipped"])
                        self.assertIn("louder than this tool ever sends", guide_terminal.SCREENS["tests"](
                            step(shown, "tests").data))
                    else:
                        self.assertEqual((len(monitor.volumes), monitor.volumes[-1]), (2, volume))
                        self.assertLessEqual(max(monitor.volumes), min(steps.VOLUME_CAP, volume + steps.VOLUME_STEP))
                        self.assertLess(kinds(shown).index("sound"), next(
                            index for index, item in enumerate(shown)
                            if item.kind == "test" and item.data["test"].item == "volume"))

    def test_without_a_yes_about_the_sound(self):
        for name, family, left_out in ((None, "PVM-1953MD", 6), (None, "PVM-20M7MDE", 5),
                                       ("PVM-1953MD", "PVM-1953MD", 1), ("PVM-20M7MDE", "PVM-20M7MDE", 1)):
            monitor = Pretend(family)
            guide, shown = self.run_picture(
                monitor, name, {"sound": "no", **({} if name else {"goal": "unlisted"})})
            self.assertEqual((monitor.volumes, kinds(shown).count("sound")), ([], 1))
            self.assertEqual(sum("the sound" in reason for _, reason in guide.report["skipped"]), left_out)

    def test_a_volume_that_cannot_be_read(self):
        monitor = Pretend()
        monitor.between = PictureControl.VOLUME
        guide, shown = self.run_picture(monitor, "PVM-1953MD")
        self.assertEqual(monitor.volumes, [])
        self.assertIn(["volume", "unread"], guide.report["skipped"])
        self.assertNotIn("sound", kinds(shown))

    def test_a_volume_that_goes_up_before_the_yes(self):
        """The monitor reports a high volume only after the plan, or only after the test was shown."""
        for kind, left in (("sound", None), ("test", "changed")):
            monitor = Pretend()
            guide = start(monitor)
            run, answer = guide.steps(), None
            with contextlib.suppress(StopIteration):
                while True:
                    item = run.send(answer)
                    volume = kind == "sound" or (item.kind == "test" and item.data["test"].item == "volume")
                    if item.kind == kind and volume:
                        monitor.picture[PictureControl.VOLUME] = 200
                    if item.kind == "stopped":
                        self.assertEqual((item.data["reason"], item.data["test"]), (left, None))
                    answer = {**ANSWERS, "tests": ("picture",), "inquiries": "yes", "test": "yes",
                              "sound": "yes"}.get(item.kind, "")
            self.assertEqual(monitor.volumes, [])
            self.assertEqual(guide.report["ended"], f"stopped: {left}" if left else "finished")


class PictureTests(GuideTests):
    def test_it_starts_anywhere_and_comes_back(self):
        for family, start_ in (("PVM-1953MD", 20), ("PVM-1953MD", -20), ("PVM-1953MD", 127), ("PVM-1953MD", -127),
                               ("PVM-14M2MDU", 0), ("PVM-14M2MDU", 255), ("PVM-20M7MDE", 100)):
            with self.subTest(family=family, start=start_):
                monitor = Pretend(family)
                for control in (PictureControl.CHROMA, PictureControl.PHASE, PictureControl.BRIGHTNESS):
                    monitor.picture[control] = start_
                before = monitor.state
                guide = start(monitor, family)
                drive(guide, {"tests": ("picture",)})
                self.assertEqual((guide.report["ended"], monitor.state), ("finished", before))
                self.assertIn("brightness", [test["item"] for test in guide.report["tests"]])

    def test_an_answer_that_does_not_match_the_screen(self):
        monitor = Pretend()
        guide = start(monitor)
        drive(guide, {"settings": "no"})
        self.assertEqual({test["control"] for test in guide.report["tests"]}, set(steps.CONTROLS) - {"picture"})
        self.assertIn(["picture", "mismatch"], guide.report["skipped"])
        self.assertNotIn(0x47, [request[0] for request in monitor.requests])

    def test_a_readback_that_the_manual_leaves_unclear(self):
        for name in ("PVM-20M2MDE", None):
            monitor = Pretend("PVM-14M2MDU")
            guide = start(monitor, name)
            drive(guide, {} if name else {"goal": "unlisted"})
            self.assertEqual(guide.report["skipped"], [["aperture", "unclear"], ["contrast", "unclear"]])
            self.assertEqual([test["item"] for test in guide.report["tests"] if test["control"] == "picture"],
                             ["chroma", "phase", "brightness", "volume"])


class FailureTests(GuideTests):
    def assert_left_as_told(self, monitor, before, shown):
        """Every setting is as before, or the last screen says how to put it back."""
        changed = {name for name in before if monitor.state[name] != before[name]}
        stopped = [item for item in shown if item.kind == "stopped"]
        test = stopped[0].data["test"] if stopped else None
        self.assertLessEqual(changed, {test.title} if test else set())
        if test:
            text = guide_terminal.SCREENS["stopped"](stopped[0].data)
            self.assertIn("PUT THIS BACK BY HAND", text)
            self.assertIn(test.words(test.old).upper(), text)
        return changed

    def test_nothing_is_sent_after_a_failure_at_any_packet(self):
        for name, family in FAMILIES.items():
            whole = Pretend(family)
            drive(start(whole, name))
            contact = len([key for key in steps.READS if key in BUILT_IN[name].model.reads])
            told = 0
            for fault in ("silent", "refused", "wrong", "garbled", "lost", "interrupted"):
                for number in range(len(whole.requests)):
                    with self.subTest(name=name, fault=fault, packet=number):
                        monitor = Pretend(family, fail_at=number, fault=fault)
                        before = monitor.state
                        guide = start(monitor, name)
                        shown = drive(guide)
                        self.assertEqual(len(monitor.requests), number + 1)
                        self.assertFalse(monitor.opened)
                        told += bool(self.assert_left_as_told(monitor, before, shown))
                        self.assertEqual("stopped" in kinds(shown), number >= contact or fault == "interrupted")
            self.assertGreater(told, 20)

    def test_a_write_that_did_nothing(self):
        whole = Pretend()
        drive(start(whole))
        stops = 0
        for number, request in enumerate(whole.requests):
            if request[0] >= 0x60:
                continue
            monitor = Pretend(fail_at=number, fault="ignored")
            before = monitor.state
            shown = drive(start(monitor))
            self.assert_left_as_told(monitor, before, shown)
            if "stopped" in kinds(shown):  # Switching off what is off already changes nothing.
                stops += 1
                self.assertEqual(step(shown, "stopped").data["reason"], "mismatch")
                self.assertLessEqual(len(monitor.requests), number + 2)
        self.assertEqual(stops, 30 - 4)

    def test_ctrl_c_at_every_question(self):
        for name, family in FAMILIES.items():
            total = sum(bool(item.asks) for item in drive(start(Pretend(family), name)))
            for number in range(total):
                with self.subTest(name=name, question=number):
                    monitor = Pretend(family)
                    before = monitor.state
                    shown, guide = [], start(monitor, name)
                    try:
                        shown = drive(guide, interrupt_at=number)
                    except KeyboardInterrupt:  # While saving, after everything was put back.
                        self.assertEqual(monitor.state, before)
                        continue
                    self.assertEqual(step(shown, "stopped").data["reason"], "interrupted")
                    asked = [item for item in shown if item.asks][number]
                    changed = self.assert_left_as_told(monitor, before, shown)
                    self.assertEqual(bool(changed), asked.kind == "seen")

    def test_something_unexpected_on_the_screen(self):
        for answers in ({"seen": "other"}, {"restored": "no"}):
            monitor = Pretend()
            before = monitor.state
            guide = start(monitor)
            shown = drive(guide, answers)
            self.assertEqual(step(shown, "stopped").data["reason"], "person")
            self.assertEqual(step(shown, "stopped").data["test"].old, monitor_input(guide, "RGB_B"))
            self.assertEqual(guide.report["tests"][0]["note"], "It went green")
            self.assertEqual(len(guide.report["tests"]), 1)
            self.assert_left_as_told(monitor, before, shown)

    def test_an_error_of_our_own_still_says_what_to_put_back(self):
        monitor = Pretend()
        guide = start(monitor)
        real = guide._apply

        def apply(test, packets, value, used):
            real(test, packets, value, used)
            raise ZeroDivisionError(PORT)
        guide._apply = apply
        shown = drive(guide)
        data = step(shown, "stopped").data
        self.assertEqual((data["reason"], data["error"]), ("internal", "ZeroDivisionError"))
        self.assertEqual(data["test"].title, "input")

    def test_no_reply(self):
        for name, extra in (("PVM-1953MD", False), ("PVM-1353MD", False), ("PVM-20M2MDE", True)):
            monitor = Pretend(FAMILIES[name], fail_at=0, fault="silent")
            shown = drive(start(monitor, name), {"no-reply": ["retry"]})
            self.assertEqual("skip-remote" in step(shown, "no-reply").choices, extra)
            self.assertEqual(kinds(shown)[-1], "saved")  # The second try worked.
        monitor = Pretend("PVM-14M2MDU", fail_at=0, fault="silent")
        drive(start(monitor, "PVM-20M2MDE"), {"no-reply": ["skip-remote"]})
        self.assertEqual(monitor.requests.count(b"\x6e"), 1)
        monitor = Pretend(fail_at=0, fault="silent")
        guide = start(monitor)
        self.assertEqual(kinds(drive(guide, {"no-reply": "report"}))[-1], "saved")
        self.assertEqual(guide.report["packets"][0]["rx"], "")
        shown = drive(start(Pretend("PVM-20M7MDE"), "PVM-1953MD"))  # It listens at another address.
        self.assertIn("no-reply", kinds(shown))

    def test_wrong_model(self):
        monitor = Pretend("PVM-1953MD")
        shown = drive(start(monitor, "PVM-20M2MDE"), {"no-fit": "report"})
        self.assertIn("15 byte(s) of data", guide_terminal.SCREENS["no-fit"](step(shown, "no-fit").data))
        self.assertEqual({request[0] for request in monitor.requests}, {0x6E, 0x60})
        shown = drive(start(Pretend(), "PVM-20M2MDE"), {"no-fit": ["model"], "model": "PVM-1953MD"})
        self.assertEqual(kinds(shown)[-1], "saved")
        text = step(shown, "report").data["text"]
        self.assertIn("PVM-20M2MDE: the reply doesn't fit this model, inquiry input", text)
        self.assertIn("Model on the label   PVM-1953MD", text)

    def test_local(self):
        for name, family in FAMILIES.items():
            monitor = Pretend(family, remote=0x22)
            shown = drive(start(monitor, name))
            self.assertEqual((monitor.requests, kinds(shown)[-1]), ([b"\x6e"], "local"))
        monitor = Pretend(remote=0x77)
        self.assertIn("local", kinds(drive(start(monitor), {"menu": "unknown"})))
        self.assertEqual(monitor.requests, [b"\x6e"])
        guide = start(Pretend(remote=0x77))
        self.assertEqual(kinds(drive(guide))[-1], "saved")  # The person read the setting in the menu.
        self.assertEqual(guide.report["remote_code"], "77")
        self.assertIn("menu-local", kinds(drive(start(Pretend()), {"menu": ["local", "both"]})))

    def test_the_port_does_not_open(self):
        monitor = Pretend(fault="closed")
        guide = start(monitor)
        self.assertEqual(kinds(drive(guide))[-1], "port-failed")
        self.assertEqual(monitor.requests, [])


def monitor_input(guide, name):
    return guide.kind.model.inputs[name]


class UnlistedModelTests(GuideTests):
    ANSWERS = {"goal": "unlisted"}

    def test_the_only_commands_are_declared_ones(self):
        guide = start(Pretend(), None)
        shown = drive(guide, self.ANSWERS)
        self.assertEqual(step(shown, "probe").data["packets"], probe.packets(1))

    def test_each_family_is_recognized(self):
        for family, address in (("PVM-1953MD", 1), ("PVM-14M2MDU", 1), ("PVM-20M7MDE", 2)):
            monitor = Pretend(family)
            before = monitor.state
            guide = start(monitor, None)
            shown = drive(guide, {**self.ANSWERS, "no-reply": ["address"]})
            self.assertEqual(kinds(shown)[-1], "saved")
            self.assertEqual("no-reply" in kinds(shown), address == 2)
            self.assertIs(guide._family, BUILT_IN[family])
            self.assertEqual((monitor.state, guide.report["model"]), (before, "PVM-9999MD"))
            self.assertEqual({test["evidence_before"] for test in guide.report["tests"]}, {"unknown"})
            self.assertEqual({entry.evidence for entry in (*guide.kind.model.reads.values(),
                                                           *guide.kind.model.writes.values())}, {"unknown"})

    def test_address_02_needs_its_own_yes(self):
        monitor = Pretend("PVM-20M7MDE")
        shown = drive(start(monitor, None), self.ANSWERS)
        self.assertEqual((kinds(shown)[-1], len(monitor.requests)), ("no-reply", 13))
        monitor = Pretend("PVM-20M7MDE")
        drive(start(monitor, None), {**self.ANSWERS, "no-reply": ["address"], "probe": ["yes", "no"]})
        self.assertEqual(len(monitor.requests), 13)

    def test_a_partial_match_gets_no_writes(self):
        whole = Pretend()
        drive(start(whole, None), {**self.ANSWERS, "match": "quit"})
        declared = [read.request for read in BUILT_IN["PVM-1953MD"].model.reads.values()]
        for number, request in enumerate(whole.requests):
            for fault in ("silent", "refused", "wrong"):
                monitor = Pretend(fail_at=number, fault=fault)
                guide = start(monitor, None)
                shown = drive(guide, {**self.ANSWERS, "match": "quit", "no-match": "report"})
                self.assertEqual("no-match" in kinds(shown), request in declared)
                self.assertEqual(monitor.requests, list(probe.INQUIRIES))
                if "no-match" in kinds(shown):
                    self.assertEqual(kinds(shown)[-1], "saved")
                    self.assertEqual(step(shown, "saved").data["drafts"], ())

    def test_two_full_matches_get_no_writes(self):
        twin = type("Twin", (BUILT_IN["PVM-1953MD"],), {"model": BUILT_IN["PVM-1953MD"].model})
        with patch.object(steps, "families", lambda: (BUILT_IN["PVM-1953MD"], twin)):
            shown = drive(start(Pretend(), None), self.ANSWERS)
        self.assertTrue(step(shown, "no-match").data["several"])

    def test_local(self):
        for family in ("PVM-1953MD", "PVM-14M2MDU", "PVM-20M7MDE"):
            monitor = Pretend(family, remote=0x22)
            shown = drive(start(monitor, None), {**self.ANSWERS, "no-reply": ["address"]})
            self.assertEqual(kinds(shown)[-1], "local")

    def test_names(self):
        shown = drive(start(Pretend(), None), {**self.ANSWERS, "name": ["", "serial 123", "pvm-1953md"]})
        self.assertEqual(kinds(shown).count("name"), 3)
        self.assertIn("already-listed", kinds(shown))
        self.assertNotIn("probe", kinds(shown))

    def test_the_drafts_work_and_verify_nothing(self):
        for family in ("PVM-1953MD", "PVM-14M2MDU", "PVM-20M7MDE"):
            guide = start(Pretend(family), None)
            files = step(drive(guide, {**self.ANSWERS, "no-reply": ["address"]}), "report").data["files"]
            self.assertEqual(sorted(files)[1:], ["pvm_9999md.py", "test_pvm_9999md.py"])
            self.assertTrue(all(files[name].rstrip() in guide_text(files) for name in list(files)[1:]))
            with self.subTest(family), tempfile.TemporaryDirectory() as folder, patch.object(
                    sys, "path", [folder, *sys.path]):
                for name in list(files)[1:]:
                    (Path(folder) / name).write_text(files[name], encoding="utf-8")
                spec = importlib.util.spec_from_file_location("draft_tests", Path(folder) / "test_pvm_9999md.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.addCleanup(sys.modules.pop, "pvm_9999md", None)
                result = unittest.TestResult()
                unittest.defaultTestLoader.loadTestsFromModule(module).run(result)
                self.assertEqual((result.testsRun, result.failures, result.errors), (2, [], []))
                self.assertGreater(len(module.CHANGES), 10)
                model = sys.modules["pvm_9999md"].PVM9999MD.model
                self.assertEqual((model.status, model.names),
                                 ("Assumed from a similar model, untested", ("PVM-9999MD",)))
                del sys.modules["pvm_9999md"]


def guide_text(files):
    return next(text for name, text in files.items() if name.endswith(".txt"))


class GateTests(GuideTests):
    def test_it_passes_only_what_was_declared_or_approved(self):
        model = BUILT_IN["PVM-1953MD"].model
        ask, change, other = (steps.packet(model, bytes.fromhex(text)) for text in ("6E", "29 35", "2A 35"))
        for sequence, passed in (
            ((ask, ask), 2), ((other,), 0), ((change, change), 1), ((change, ask, other), 2), ((other, change), 0),
        ):
            monitor, records = Pretend(), []
            gate = Gate(monitor, model, [ask], records, 0)
            gate.open()
            gate.approve((change,))
            with contextlib.suppress(GateClosed):
                for raw in sequence:
                    gate.write(raw)
                    while gate.read(1, 0):
                        pass
            self.assertEqual((len(monitor.requests), len(records)), (passed, passed))

    def test_the_library_cannot_ask_again_after_a_missing_reply(self):
        monitor = Pretend(fail_at=0, fault="silent")
        model = BUILT_IN["PVM-1953MD"].model
        gate = Gate(monitor, model, [steps.packet(model, b"\x6d\x80")], [], 0)
        gate.approve((steps.packet(model, bytes.fromhex("29 35")),))
        with BUILT_IN["PVM-1953MD"](transport=gate) as connected:
            with self.assertRaises(driver.UncertainWriteError):
                connected.set_tally(True)
        self.assertEqual(len(monitor.requests), 1)


class ReportTests(GuideTests):
    def test_nothing_private(self):
        with patch.object(steps.getpass, "getuser", lambda: "jdoe"), patch.object(
                steps.platform, "node", lambda: "jdoes-mac"):
            private = (f"{PORT} cu.usbserial-SN12345 {Path.home()}/x jdoe JDOES-MAC a@example.com COM12 "
                       "/dev/ttyUSB3 C:\\Users\\me")
            for answers, monitor in (({}, Pretend()), ({"seen": "other"}, Pretend()),
                                     ({}, Pretend(fail_at=9, fault="lost"))):
                guide = start(monitor)
                shown = drive(guide, {**answers, "setup-notes": private, "setup-adapter": "FTDI\n\x1b[31mred",
                                      "describe": private, "settings": "no", "difference": private})
                text = step(shown, "report").data["text"]
                for word in (PORT, "SN12345", str(Path.home()), "jdoe", "example.com", "COM12", "ttyUSB3", "Users",
                             "\x1b", "USB serial"):
                    self.assertNotIn(word.lower(), text.lower())
                self.assertIn("[removed]", text)
        self.assertEqual(steps.clean("The common component is a Sony", ()), "The common component is a Sony")

    def test_monitor_and_person_are_separate(self):
        guide = start(Pretend())
        shown = drive(guide, {"seen": ["nothing", "unsure"], "tests": ("scan",)})
        first, second = guide.report["tests"]
        self.assertEqual((first["monitor_reported"], first["person_saw"]), ("overscan", "nothing"))
        self.assertEqual((second["monitor_reported"], second["person_saw"]), ("underscan", "unsure"))
        text = step(shown, "report").data["text"]
        self.assertEqual(json.loads(text.split("\nDATA\n")[1]), guide.report)
        self.assertIn("a maintainer must review it", text)
        self.assertIn("scan: overscan, then normal", text)
        self.assertIn("picture: not chosen", text)

    def test_an_unfinished_value_is_not_listed_as_tried(self):
        guide = start(Pretend())
        text = step(drive(guide, {"seen": "other"}), "report").data["text"]
        self.assertIn("NOT PUT BACK BY THE TOOL: input: RGB B", text)
        self.assertIn("VALUES TRIED, in finished tests. Nothing else is covered.\n\nNOT TESTED", text)


class TerminalTests(GuideTests):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)

    def run_cli(self, monitor, answers, *arguments):
        """Run `pvm-serial guide`. An answer is text, or an exception to raise."""
        answers, output = iter(answers), io.StringIO()

        def ask(prompt=""):
            print(prompt, end="")
            answer = next(answers)
            if isinstance(answer, type):
                raise answer
            print(answer)
            return answer

        guide = lambda *args, **options: Guide(  # noqa: E731
            *args, **options, connect=lambda *settings: monitor, ports=lambda: [(PORT, "USB")])
        with patch.object(cli, "Guide", guide), patch("builtins.input", ask), contextlib.redirect_stdout(
                output), contextlib.redirect_stderr(output):
            try:
                status = cli.main([*arguments, "guide"])
            except SystemExit as exc:
                status = exc.code
        return status, output.getvalue()

    def test_from_start_to_finish(self):
        monitor = Pretend()
        models = sorted(BUILT_IN)
        answers = ["1", str(models.index("PVM-1953MD") + 1), "x", "1", "1", "yes", "1", "9", "2 3",
                   *["yes", "1", "1"] * 3, "FTDI", "", "", "", "1"]
        status, output = self.run_cli(monitor, answers)
        self.assertEqual(status, 0, output)
        (report,) = Path().iterdir()
        self.assertRegex(report.name, r"^pvm-report-PVM-1953MD-\d{8}-\d{6}\.txt$")
        self.assertIn(report.name, output)
        self.assertNotIn(PORT, report.read_text(encoding="utf-8"))
        for words in ("CABINET CLOSED", "TEST 1 of 3: SCAN, normal to overscan", "02 04 01 41 29 36 5B",
                      'called "Results"', "Type a number from 1 to"):
            self.assertIn(words, output)

    def test_ctrl_c_and_the_command_to_put_it_back(self):
        for stop in (KeyboardInterrupt, EOFError):
            monitor = Pretend()
            status, output = self.run_cli(
                monitor, ["1", "yes", "1", "", "yes", stop, "", "", "", "", "2"],
                "--model", "PVM-1953MD", "--port", PORT)
            self.assertEqual(status, 1, output)
            self.assertIn("PUT THIS BACK BY HAND\n  INPUT RGB B", output)
            line = next(line for line in output.splitlines() if line.endswith("input rgb-b"))
            with patch.object(driver, "SerialTransport", lambda *settings: monitor), contextlib.redirect_stdout(
                    io.StringIO()):
                self.assertEqual(cli.main(shlex.split(line)[1:]), 0)
            self.assertEqual(monitor.input, 0x60)

    def test_every_command_to_put_a_setting_back(self):
        for name, family in FAMILIES.items():
            tests = step(drive(start(Pretend(family), name)), "tests").data["tests"]
            for test in tests:
                monitor = Pretend(family)
                before = monitor.state
                for raw in test.change:
                    monitor.respond(raw[4:-1])
                self.assertNotEqual(monitor.state, before)
                lines = guide_terminal._commands(test, name, PORT).splitlines()[-2:]
                for line in lines:
                    with patch.object(driver, "SerialTransport", lambda *settings, monitor=monitor: monitor), (
                            contextlib.redirect_stdout(io.StringIO())):
                        self.assertEqual(cli.main(shlex.split(line)[1:]), 0, line)
                self.assertEqual(monitor.state, before)

    def test_a_second_ctrl_c_leaves(self):
        monitor = Pretend()
        status, output = self.run_cli(monitor, ["1", "yes", "1", "", KeyboardInterrupt, KeyboardInterrupt],
                                      "--model", "PVM-1953MD", "--port", PORT)
        self.assertEqual(status, 130)
        self.assertIn("nothing to put back", output)
        self.assertEqual(list(Path().iterdir()), [])

    def test_a_second_ctrl_c_while_the_port_closes(self):
        monitor = Pretend()

        def close():
            if monitor.input != 0x60:
                raise KeyboardInterrupt
        monitor.close = close
        status, output = self.run_cli(monitor, ["1", "yes", "1", "", "yes", KeyboardInterrupt],
                                      "--model", "PVM-1953MD", "--port", PORT)
        self.assertEqual(status, 130)
        self.assertIn("PUT THIS BACK BY HAND: input RGB B", output)

    def test_enter_never_sends(self):
        monitor = Pretend()
        self.run_cli(monitor, ["1", ""], "--model", "PVM-1953MD", "--port", PORT)
        self.assertEqual(monitor.requests, [])
        self.run_cli(monitor, ["1", "yes", "1", "3", "", "", "", "", "", "2"], "--model", "PVM-1953MD", "--port", PORT)
        self.assertEqual([request for request in monitor.requests if request[0] < 0x60], [])

    def test_safe_mode_and_opt_ins_are_refused(self):
        for options in (("--safe-mode", "off"), ("--allow-unverified", "input"), ("--json",)):
            monitor = Pretend()
            status, output = self.run_cli(monitor, [], *options)
            self.assertEqual((status, monitor.requests), (2, []))
            self.assertIn("never turns safe mode off", output)

    def test_a_folder_that_cannot_be_written(self):
        Path("taken.txt").write_text("mine", encoding="utf-8")
        Path("other").mkdir()
        with patch("builtins.input", lambda prompt: "other"), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(guide_terminal._write({"taken.txt": "new"}))
        self.assertEqual((Path("taken.txt").read_text(), Path("other/taken.txt").read_text()), ("mine", "new"))
        with patch("builtins.input", lambda prompt: ""), contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(guide_terminal._write({"taken.txt": "new"}))

    def test_every_step_has_a_screen(self):
        source = Path(steps.__file__).read_text(encoding="utf-8")
        for kind in guide_terminal.SCREENS:
            self.assertTrue(f'"{kind}"' in source or kind.startswith("setup-"), kind)


if __name__ == "__main__":
    unittest.main()
