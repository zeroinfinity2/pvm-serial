"""What version 0.1.0 sends, returns and refuses, frozen in golden_0_1_0.json.

The file was recorded from 0.1.0 (commit 42865ab). A later version must reproduce it: only
the imports below and `use_limits_of_0_1_0` may change. Don't record it again to make a failing test pass.
No test here opens a serial port. The simulated monitor runs on a simulated clock, so
the recorded times are exact: one millisecond for each byte received.
"""

import inspect
import json
import logging
import sys
import unittest
from collections import deque
from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from unittest.mock import Mock, call, patch

from pvm_serial import PictureControl, PictureLimits, PVMError, ScanMode, SignalType, SyncMode, TransportError
from pvm_serial import exceptions as errors
from pvm_serial import monitor as driver
from pvm_serial.models.pvm_1953md import MODEL, ExperimentalInquiry, Input, PVM1953MD, inquire
from pvm_serial.protocol import FrameReader, build_frame

TESTS = Path(__file__).resolve().parent
GOLDEN = TESTS / "golden_0_1_0.json"
CAPTURES = TESTS.parent / "research" / "captures"
SECONDS_PER_BYTE = 0.001
ACK = bytes.fromhex("02 03 41 01 04 B7")
NAK_00 = bytes.fromhex("02 04 41 01 05 00 B5")
NAK_01 = bytes.fromhex("02 04 41 01 05 01 B4")
PICTURE_OFFSETS = {0x01: 1, 0x02: 3, 0x04: 5, 0x08: 7, 0x10: 9, 0x80: 11}
NEUTRAL = {"chroma": 0x800, "phase": 0x800, "brightness": 0x800, "aperture": 0, "contrast": 0x800, "volume": 0}


def use_limits_of_0_1_0(test):
    """Put 0.1.0's picture limits and steps back for one test. Tests on the monitor have widened them since."""
    limits = {control: PictureLimits(0, 1, 1) for control in MODEL.picture}
    limits[PictureControl.BRIGHTNESS] = PictureLimits(-20, 1, 20)
    capabilities = replace(PVM1953MD.capabilities, picture_limits=tuple(limits.items()))
    model = replace(MODEL, picture=limits, picture_across_zero=frozenset())
    for change in (patch.object(PVM1953MD, "model", model), patch.object(PVM1953MD, "capabilities", capabilities)):
        change.start()
        test.addCleanup(change.stop)


def reply(command, data=b""):
    return build_frame(0x41, 0x01, command, data)


def words(**steps):
    """The picture register block with each named control moved by whole steps."""
    return b"\x01" + b"".join(
        (neutral + 16 * steps.get(name, 0)).to_bytes(2, "big") for name, neutral in NEUTRAL.items())


class Monitor:
    """A scripted monitor. It is its own transport and its own clock."""

    def __init__(self, *, input=0x60, flags=0, rgb=0x69, remote=0x12, picture=None, replies=(), fail=()):
        self.now = 0.0
        self.input, self.flags, self.rgb, self.remote = input, flags, rgb, remote
        self.picture = bytearray(words() if picture is None else picture)
        self.replies = deque(replies)  # None answers normally, bytes replace the answer,
        self.fail = set(fail)          # and ("drop", bytes) obeys but answers with the bytes.
        self.rx = bytearray()
        self.arrives = 0.0
        self.log = []
        self.reads = []

    def note(self, event):
        self.log.append(f"{self.now:.3f} {event}")

    def open(self):
        self.note("open")
        if "open" in self.fail:
            raise TransportError("simulated open failure")

    def close(self):
        self.note("close")
        if "close" in self.fail:
            raise TransportError("simulated close failure")

    def read(self, size, timeout):
        self.reads.append(f"{self.now:.3f} read {size} {timeout:.3f}")
        if "read" in self.fail:
            raise TransportError("simulated read failure")
        if not self.rx or self.arrives >= self.now + timeout:
            self.now += timeout
            return b""
        self.now = max(self.now, self.arrives) + SECONDS_PER_BYTE
        data = bytes(self.rx[:size])
        del self.rx[:size]
        return data

    def write(self, raw):
        self.note(raw.hex(" ").upper())
        if "write" in self.fail:
            raise TransportError("simulated write failure")
        scripted = self.replies.popleft() if self.replies else None
        if isinstance(scripted, bytes):
            self.rx.extend(scripted)
            return
        answer = self.answer(raw[4:-1])
        if scripted is not None:
            kind, value = scripted
            if kind == "drop":
                answer = value
            else:
                self.arrives = self.now + value
        self.rx.extend(answer)

    def answer(self, request):
        command, data = request[0], request[1:]
        if request == b"\x6e":
            return reply(0x7E, bytes((self.remote,)))
        if request == b"\x60\x01":
            return reply(0x70, bytes((1, self.input)) + bytes(13))
        if request == b"\x6d\x80":
            return reply(0x7D, bytes((0x80, self.flags)))
        if request == b"\x6d\x10":
            return reply(0x7D, bytes((0x10, self.rgb)))
        if request == b"\x62\x01":
            return reply(0x72, bytes(self.picture))
        if request == b"\x6b":
            return reply(0x7B, b"2222")
        if command == 0x21:
            self.input = data[1]
        elif command in (0x29, 0x2A):
            mask = {0x33: 2, 0x35: 8, 0x36: 4}[data[0]]
            self.flags = self.flags | mask if command == 0x29 else self.flags & ~mask
        elif command == 0x2F:
            self.rgb = data[0]
        elif command == 0x47:
            offset = PICTURE_OFFSETS[data[0]]
            delta = int.from_bytes(data[1:], "big")
            moved = int.from_bytes(self.picture[offset:offset + 2], "big") + (
                delta - 0x1000 if delta & 0x800 else delta)
            self.picture[offset:offset + 2] = moved.to_bytes(2, "big")
        else:
            raise AssertionError(f"Unexpected request {request.hex(' ')}")
        return ACK


def encode(value):
    """A value as JSON with its type names, so that a changed type is a changed result."""
    if isinstance(value, PVMError) or isinstance(value, (TypeError, ValueError)):
        found = {"error": type(value).__name__, "message": str(value)}
        found.update((name, encode(item)) for name, item in sorted(vars(value).items()))
        if value.__cause__ is not None:
            found["cause"] = f"{type(value.__cause__).__name__}: {value.__cause__}"
        return found
    if is_dataclass(value):
        found = {"type": type(value).__name__}
        found.update((field.name, encode(getattr(value, field.name))) for field in fields(value))
        for name in ("tally", "overscan", "underscan", "scan_mode"):
            if found["type"] == "SwitchStatus":
                found[name] = encode(getattr(value, name))
        return found
    if isinstance(value, Enum):
        return str(type(value).__name__) + "." + value.name
    if isinstance(value, bytes):
        return value.hex(" ").upper()
    if isinstance(value, datetime):
        return "UTC" if value.utcoffset() == timedelta(0) else "not UTC"
    if isinstance(value, (tuple, list)):
        return [encode(item) for item in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise AssertionError(f"No encoding for {value!r}")


def attempt(operation):
    try:
        return encode(operation())
    except (PVMError, TypeError, ValueError) as exc:
        return encode(exc)


def run(operation, monitor=None, *, opened=True, reads=False, **options):
    """One operation on a new connection: what it sent and when, and what came of it."""
    monitor = Monitor() if monitor is None else monitor
    with patch.object(driver, "monotonic", lambda: monitor.now):
        client = PVM1953MD(transport=monitor, **options)
        if opened:
            client.open()
        monitor.log.clear()
        result = attempt(lambda: operation(client))
    found = {"log": monitor.log, "end": round(monitor.now, 6), "result": result}
    if any(" read 1 " not in read for read in monitor.reads):
        raise AssertionError("The driver reads one byte at a time")
    if reads:
        found["reads"] = monitor.reads
    return found


OPERATIONS = {
    "get_input": lambda m: m.get_input(),
    "get_remote_status": lambda m: m.get_remote_status(),
    "get_switches": lambda m: m.get_switches(),
    "get_status": lambda m: m.get_status(),
    "get_rgb_configuration": lambda m: m.get_rgb_configuration(),
    "get_picture_settings": lambda m: m.get_picture_settings(),
    "set_input": lambda m: m.set_input(Input.RGB_A),
    "set_tally": lambda m: m.set_tally(True),
    "set_scan_mode": lambda m: m.set_scan_mode(ScanMode.UNDERSCAN),
    "set_rgb_a_configuration": lambda m: m.set_rgb_a_configuration(SignalType.RGB, SyncMode.INTERNAL),
    "set_picture": lambda m: m.set_picture(PictureControl.BRIGHTNESS, -1),
    "inquire": lambda m: inquire(m, ExperimentalInquiry.REPLY_7B),
}
PUBLIC_METHODS = (
    "__init__", "open", "close", "get_input", "set_input", "get_remote_status", "get_switches", "get_status",
    "set_tally", "set_scan_mode", "get_rgb_configuration", "set_rgb_a_configuration", "get_picture_settings",
    "set_picture", "set_chroma", "set_phase", "set_brightness", "set_aperture", "set_contrast", "set_volume",
)
ERRORS = (
    "ChecksumError", "NegativeAcknowledgement", "PVMError", "ProtocolError", "ResponseTimeout", "TransportError",
    "UncertainWriteError", "UnexpectedResponse", "UnsupportedValue", "VerificationError",
)
READ_REPLIES = {
    b"\x60\x01": "get_input", b"\x6e": "get_remote_status", b"\x6d\x80": "get_switches",
    b"\x6d\x10": "get_rgb_configuration", b"\x62\x01": "get_picture_settings",
}


def interface():
    """Signatures, capabilities, the base classes of the errors, and constructor refusals."""
    found = {name: {parameter.name: parameter.kind.name + (
                    "" if parameter.default is parameter.empty else f" = {parameter.default!r}")
                    for parameter in inspect.signature(getattr(PVM1953MD, name)).parameters.values()}
             for name in PUBLIC_METHODS}
    found["capabilities"] = encode(PVM1953MD.capabilities)
    found["errors"] = {name: [base.__name__ for base in getattr(errors, name).__mro__[1:-1]] for name in ERRORS}
    for name, options in {
        "no port": {}, "port and transport": {"port": "x", "transport": Monitor()},
        **{f"timeout {value}": {"transport": Monitor(), "timeout": value}
           for value in (0, -1, float("inf"), float("nan"))},
        **{f"write timeout {value}": {"transport": Monitor(), "write_timeout": value}
           for value in (0, float("nan"))},
    }.items():
        found[f"construct: {name}"] = attempt(lambda: PVM1953MD(**options) and None)
    return found


def decoding():
    """Every value of each one-byte field, through the public getters."""
    found = {}
    for operation, field in (("get_input", "input"), ("get_remote_status", "remote"),
                             ("get_switches", "flags"), ("get_rgb_configuration", "rgb")):
        for value in range(256):
            result = run(OPERATIONS[operation], Monitor(**{field: value}))["result"]
            found[f"{operation} {value:02X}"] = result["value"]
    return found


def writes():
    found = {}
    for selected in Input:
        found[f"input {selected.name}"] = run(lambda m: m.set_input(selected))
    for enabled in (True, False):
        for flags in (0x00, 0x08, 0x0E):
            found[f"tally {enabled} from {flags:02X}"] = run(lambda m: m.set_tally(enabled), Monitor(flags=flags))
    for mode in ScanMode:
        for flags in (0x00, 0x02, 0x04, 0x06, 0x08, 0x0A, 0x0C, 0x0E):
            found[f"scan {mode.name} from {flags:02X}"] = run(lambda m: m.set_scan_mode(mode), Monitor(flags=flags))
    for signal in SignalType:
        for sync in SyncMode:
            for rgb in (*range(0x60, 0x70), 0xE5, 0x59):
                found[f"RGB A {signal.name} {sync.name} from {rgb:02X}"] = run(
                    lambda m: m.set_rgb_a_configuration(signal, sync), Monitor(rgb=rgb))
    for control in PictureControl:
        name = control.value
        brightness = control is PictureControl.BRIGHTNESS
        targets = range(-22, 4) if brightness else (-2, -1, 0, 1, 2)
        for start in (-20, 0, 1) if brightness else (0, 1):
            for target in targets:
                found[f"{name} {start} to {target}"] = run(
                    lambda m: m.set_picture(control, target), Monitor(picture=words(**{name: start})))
        outside = [2] if name in ("aperture", "volume") else [2, -21 if brightness else -1]
        for start in outside:
            found[f"{name} from {start} outside"] = run(
                lambda m: m.set_picture(control, 0), Monitor(picture=words(**{name: start})))
        unaligned = bytearray(words())
        unaligned[2 + 2 * list(NEUTRAL).index(name)] += 1
        found[f"{name} from an unaligned word"] = run(
            lambda m: m.set_picture(control, 0), Monitor(picture=unaligned))
        found[f"set_{name}"] = run(lambda m: getattr(m, f"set_{name}")(1))
    return found


def refusals():
    calls = {
        "set_input 0x40": lambda m: m.set_input(0x40),
        "set_input RGB_A": lambda m: m.set_input("RGB_A"),
        "set_tally 1": lambda m: m.set_tally(1),
        "set_scan_mode normal": lambda m: m.set_scan_mode("normal"),
        "set_rgb_a_configuration 1 1": lambda m: m.set_rgb_a_configuration(1, 1),
        "set_picture brightness": lambda m: m.set_picture("brightness", 0),
        **{f"set_brightness {value!r}": lambda m, value=value: m.set_brightness(value)
           for value in (True, 0.0, "0", None)},
        "inquire 6B": lambda m: inquire(m, b"\x6b"),
    }
    found = {name: run(operation) for name, operation in calls.items()}
    for name, operation in OPERATIONS.items():
        found[f"closed {name}"] = run(operation, opened=False)
    return found


def faults():
    """Replies that are late, lost, damaged, refused or somebody else's."""
    good = reply(0x7E, b"\x12")
    first_reply = {
        "NAK 01": NAK_01, "NAK 00": NAK_00, "no reply": b"", "acknowledgement": ACK,
        "bad checksum": good[:-1] + b"\x00", "wrong address": build_frame(0x01, 0x41, 0x7E, b"\x12"),
        "long NAK": reply(0x05, b"\x01\x02"), "short frame": b"\x02\x01\x41\xbe", "truncated": good[:-2],
        "noise": b"\x00\xff\x55",
        "lost acknowledgement": ("drop", b""), "obeyed but refused": ("drop", NAK_01),
        "after 0.9 s": ("delay", 0.9), "after 1.1 s": ("delay", 1.1),
    }
    found = {f"{operation}: {name}": run(OPERATIONS[operation], Monitor(replies=[value]))
             for operation in OPERATIONS if operation != "inquire" for name, value in first_reply.items()}
    for name, value in {
        "noise then reply": b"\x00\xff" + good, "damaged then good": good[:-1] + b"\x00" + good,
        "wrong address then good": build_frame(0x01, 0x41, 0x7E, b"\x22") + good,
        "damaged length then good": b"\x02\xfe\x41" + good, "two replies": good + reply(0x7E, b"\x22"),
        "wrong length": reply(0x7E, b"\x12\x12"),
    }.items():
        found[f"get_remote_status: {name}"] = run(OPERATIONS["get_remote_status"], Monitor(replies=[value]), reads=True)
    found["get_switches: other selector first"] = run(
        OPERATIONS["get_switches"], Monitor(replies=[reply(0x7D, b"\x10\x69") + reply(0x7D, b"\x80\x08")]))
    ordinary = None
    for operation, before in (("set_input", 0), ("set_tally", 0), ("set_scan_mode", 0), ("set_scan_mode", 2),
                              ("set_rgb_a_configuration", 1), ("set_picture", 1)):
        for name, scripted in {
            "acknowledged without effect": [ACK], "lost write": [b""],
            "readback lost": [ordinary, b""], "readback refused": [ordinary, NAK_01],
            "acknowledgement and readback lost": [b"", b""],
        }.items():
            replies = [ordinary] * before + scripted
            found[f"{operation} write {before}: {name}"] = run(OPERATIONS[operation], Monitor(replies=replies))
    for failure in ("write", "read"):
        for operation in OPERATIONS:
            found[f"{operation}: {failure} failure"] = run(OPERATIONS[operation], Monitor(fail=[failure]))
    return found


def timing():
    """Each read's time and timeout, with the default and with a shorter reply timeout."""
    found = {f"{name}, reads": run(OPERATIONS[name], reads=True) for name in ("get_input", "set_input", "set_picture")}
    found["silent, 1 s"] = run(OPERATIONS["get_input"], Monitor(replies=[b""]), reads=True)
    found["silent, 0.25 s"] = run(OPERATIONS["get_input"], Monitor(replies=[b""]), reads=True, timeout=0.25)
    found["set_input after 0.4 s, 0.25 s"] = run(
        OPERATIONS["set_input"], Monitor(replies=[("delay", 0.4)]), reads=True, timeout=0.25)
    return found


def connection():
    """Opening and closing, and what the driver logs."""
    def session(monitor, *steps):
        client = PVM1953MD(transport=monitor)
        results = [attempt(lambda: step(client) and None) for step in steps]
        return {"log": monitor.log, "results": results}

    def fail_inside(client):
        with client:
            raise ValueError("raised inside the block")

    def use(client):
        with client as opened:
            return opened is client

    found = {
        "open twice, close twice": session(
            Monitor(), *(lambda m: m.open(), lambda m: m.open(), lambda m: m.close(), lambda m: m.close())),
        "with block": session(Monitor(), use, use),
        "open failure": session(Monitor(fail=["open"]), lambda m: m.open(), lambda m: m.get_input()),
        "close failure": session(Monitor(fail=["close"]), use, lambda m: m.close()),
    }
    with patch.object(driver.LOGGER, "exception") as logged:
        found["close failure inside another"] = session(Monitor(fail=["close"]), fail_inside)
        found["close failure inside another"]["logged"] = [str(item.args[0]) for item in logged.mock_calls]
    records = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(
        f"{record.levelname} {record.getMessage()} | {record.direction} {record.packet_hex}")
    level = driver.LOGGER.level
    driver.LOGGER.addHandler(handler)
    driver.LOGGER.setLevel(logging.DEBUG)
    try:
        run(OPERATIONS["set_tally"], Monitor(replies=[reply(0x7E, b"\x12") + ACK]))
    finally:
        driver.LOGGER.removeHandler(handler)
        driver.LOGGER.setLevel(level)
    found["logging"] = records
    return found


def serial_port():
    """The settings and the order of calls on pyserial, which is replaced by a mock."""
    port = Mock()
    port.write.side_effect = len
    port.read.return_value = b"\x02"
    port.timeout = 0.02
    events = []

    class Port:
        """Keeps attribute assignments in the same order as the calls."""

        def __setattr__(self, name, value):
            events.append(f"{name} = {value!r}")
            setattr(port, name, value)

        def __getattr__(self, name):
            value = getattr(port, name)
            if not callable(value):
                return value
            return lambda *args: (events.append(f"{name}{args!r}"), value(*args))[1]

    found = {}
    with patch("serial.Serial", return_value=Port()) as create:
        client = PVM1953MD("test-port").open()
        client._transport.write(b"123")
        client._transport.read(1, 0.5)
        client._transport.read(1, 0.005)
        client._transport.read(1, 0.005)
        client.close()
        found["options"] = {name: str(value) for name, value in sorted(create.call_args.kwargs.items())}
        found["positional"] = len(create.call_args.args)
    found["events"] = events
    closed = PVM1953MD("test-port", write_timeout=0.5)._transport
    found["closed write"] = attempt(lambda: closed.write(b"1"))
    found["closed read"] = attempt(lambda: closed.read(1, 0.5))
    for name in ("open", "write", "read", "close"):
        broken = Mock(timeout=0.02)
        broken.write.side_effect = len
        broken.read.return_value = b"\x02"
        getattr(broken, name).side_effect = OSError("simulated")
        with patch("serial.Serial", return_value=broken):
            transport = PVM1953MD("test-port", write_timeout=0.5)._transport
            found[f"{name} failure"] = [attempt(step) for step in (
                transport.open, lambda: transport.write(b"1"), lambda: transport.read(1, 0.5), transport.close)]
            found[f"{name} failure closes"] = broken.mock_calls.count(call.close())
    return found


def captured():
    """Every distinct exchange in research/captures, through the public operations."""
    exchanges = set()

    def walk(value):
        if isinstance(value, dict):
            if isinstance(value.get("tx"), str):
                exchanges.add((bytes.fromhex(value["tx"]), bytes.fromhex(value.get("rx") or "")))
            value = list(value.values())
        if isinstance(value, list):
            for item in value:
                walk(item)

    for path in sorted(CAPTURES.glob("*.json")):
        walk(json.loads(path.read_bytes()))
    inquiries = {inquiry.value: inquiry for inquiry in ExperimentalInquiry}
    found = {}
    for tx, rx in sorted(exchanges):
        request = tx[4:-1]
        name = f"{tx.hex(' ')} > {rx.hex(' ')}".upper()
        if request in READ_REPLIES:
            found[name] = run(OPERATIONS[READ_REPLIES[request]], Monitor(replies=[rx]))
        elif request in inquiries:
            found[name] = run(lambda m: inquire(m, inquiries[request]), Monitor(replies=[rx]))
        else:
            # A write, or a request the driver does not offer: the frames alone.
            reader = FrameReader()
            reader.feed(rx)
            found[name] = {"framed": build_frame(0x01, 0x41, request[0], request[1:]).hex(" ").upper(),
                           "reply": attempt(reader.pop)}
    return found


SECTIONS = (interface, decoding, writes, refusals, faults, timing, connection, serial_port, captured)


def dump():
    """One line for each case, so that a difference reads as one."""
    sections = []
    for section in SECTIONS:
        cases = section()
        lines = ",\n".join(f"  {json.dumps(name)}: {json.dumps(value)}" for name, value in cases.items())
        sections.append(f" {json.dumps(section.__name__)}: {{\n{lines}\n }}")
    return "{\n" + ",\n".join(sections) + "\n}\n"


class GoldenTests(unittest.TestCase):
    maxDiff = 4000

    def setUp(self):
        use_limits_of_0_1_0(self)

    @classmethod
    def setUpClass(cls):
        cls.golden = json.loads(GOLDEN.read_text(encoding="utf-8"))

    def test_every_section_is_recorded(self):
        self.assertEqual(list(self.golden), [section.__name__ for section in SECTIONS])


def _compare(section):
    def test(self):
        found = json.loads(json.dumps(section()))
        if section is interface:
            # A later version may add optional keywords.
            for name in PUBLIC_METHODS:
                recorded = self.golden["interface"][name]
                added = {key: kind for key, kind in found[name].items() if key not in recorded}
                self.assertTrue(all(kind.startswith("KEYWORD_ONLY = ") for kind in added.values()), added)
                found[name] = {key: kind for key, kind in found[name].items() if key in recorded}
        self.assertEqual(list(found), list(self.golden[section.__name__]))
        for name, expected in self.golden[section.__name__].items():
            with self.subTest(name):
                self.assertEqual(found[name], expected)
    return test


for _section in SECTIONS:
    setattr(GoldenTests, f"test_{_section.__name__}", _compare(_section))


if __name__ == "__main__":
    if sys.argv[1:] == ["record"]:
        GOLDEN.write_text(dump(), encoding="utf-8", newline="\n")
    else:
        unittest.main()
