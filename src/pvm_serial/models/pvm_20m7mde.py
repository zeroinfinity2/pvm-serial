"""Sony PVM-20M7MDE. From Sony's manual, untested.

Page numbers are those of the Interface Manual for Programmers, 3-810-592-11(1).
"""

from __future__ import annotations

from collections.abc import Callable
from enum import IntEnum

from ..common import (
    RGB_BYTES, WhiteBalance, by_name, combine, decode_rgb, degauss_write, enum_or_none, input_write, rgb_write,
    sub_control_write, tally_write,
)
from ..declaration import Evidence, Model, Read, SerialSettings, Write
from ..monitor import Monitor
from ..types import Change, InputStatus, Observation, PictureControl, PictureLimits, PictureValue, RemoteStatus, ScanMode


class Input(IntEnum):
    LINE_A = 0x00
    LINE_B = 0x20
    RGB_A = 0x40
    RGB_B = 0x60


class RemoteMode(IntEnum):
    """Who controls the monitor. RemoteStatus.code has the whole byte."""

    REMOTE = 0b01  # The front panel is locked.
    LOCAL = 0b10
    REMOTE_AND_LOCAL = 0b11


class Saved(IntEnum):
    """What save() can store. White balance is left out: p. 8 gives two bits the same label."""

    SUB_CONTROL = 0x01
    LANDING = 0x08


class Restored(IntEnum):
    """What reset() can restore."""

    WHITE_BALANCE_USER_2 = 0x01
    WHITE_BALANCE_USER_1 = 0x02
    SUB_CONTROL = 0x04
    LANDING = 0x08


# In the order of their bits, which is the order of the reply's bytes (p. 11).
SUB_CONTROLS = (PictureControl.CHROMA, PictureControl.BRIGHTNESS, PictureControl.APERTURE,
                PictureControl.CONTRAST, PictureControl.VOLUME)
SUB_CONTROL_BITS = 0x9D
BYTE = PictureLimits(0, 255, None)
PERCENT = PictureLimits(0, 100, None)


def input_status(data: bytes) -> InputStatus:
    code = data[0] & 0xE0
    return InputStatus(enum_or_none(Input, code), code)


def scan_mode(data: bytes) -> ScanMode | None:
    return {0b00: ScanMode.NORMAL, 0b01: ScanMode.UNDERSCAN}.get(data[0] & 3)


def scan_write(mode: ScanMode) -> bytes:
    return bytes((0x21, 0x10, mode is ScanMode.UNDERSCAN, 0x00))


def remote_status(data: bytes) -> RemoteStatus:
    return RemoteStatus(enum_or_none(RemoteMode, data[0] >> 4 & 3), data[0])


def sub_controls(data: bytes) -> dict[PictureControl, PictureValue]:
    return {control: PictureValue(value, value) for control, value in zip(SUB_CONTROLS, data[1:], strict=True)}


def white_balance(data: bytes) -> dict[WhiteBalance, int]:
    return dict(zip(WhiteBalance, data[1:], strict=True))


def reset_write(*items: Restored) -> bytes:
    flags = combine(items)
    balance = flags & (Restored.WHITE_BALANCE_USER_1 | Restored.WHITE_BALANCE_USER_2)
    return bytes((0x4E, flags, combine(WhiteBalance) if balance else 0,
                  SUB_CONTROL_BITS if flags & Restored.SUB_CONTROL else 0))


DOCUMENTED = Evidence.DOCUMENTED
MANUAL = "3-810-592-11, p. "

MODEL = Model(
    names=("PVM-20M7MDE",),
    serial=SerialSettings(baudrate=9600, bytesize=8, parity="E", stopbits=1),  # p. 3
    monitor_address=0x02,  # p. 4
    controller_address=0x41,  # p. 4 allows 41 to 7F.
    reply_offset=0x10,  # p. 5
    reads={
        "input": Read(b"\x60", input_status, DOCUMENTED, MANUAL + "6 and 10-11", length=2),
        "scan": Read(b"\x60", scan_mode, DOCUMENTED, MANUAL + "6 and 10-11", length=2),
        "remote": Read(b"\x6e", remote_status, DOCUMENTED, MANUAL + "10 and 12", length=1),
        "rgb": Read(b"\x6d\x10", decode_rgb, DOCUMENTED, MANUAL + "7 and 10-11", length=2, prefix=b"\x10"),
        "picture": Read(bytes((0x6B, SUB_CONTROL_BITS)), sub_controls, DOCUMENTED, MANUAL + "10-11",
                        length=6, prefix=bytes((SUB_CONTROL_BITS,))),
        "white_balance": Read(b"\x61\x04", white_balance, DOCUMENTED, MANUAL + "10-11", length=7, prefix=b"\x04"),
        "landing": Read(b"\x6c", lambda data: data[0], DOCUMENTED, MANUAL + "10-11", length=1),
    },
    writes={
        "input": Write(input_write, DOCUMENTED, MANUAL + "6"),
        "scan": Write(scan_write, DOCUMENTED, MANUAL + "6"),
        "tally": Write(tally_write, DOCUMENTED, MANUAL + "6-7",
                       warning="The monitor writes each tally change to its nonvolatile memory."),
        "rgb": Write(rgb_write, DOCUMENTED, MANUAL + "7", values=RGB_BYTES),
        "picture": Write(sub_control_write, DOCUMENTED, MANUAL + "9"),
        "white_balance": Write(lambda item, value: bytes((0x40, 0x04, item, value)), DOCUMENTED, MANUAL + "8",
                               harmful=True,
                               warning="It changes the monitor's color calibration."),
        "landing": Write(lambda value: bytes((0x4D, value)), DOCUMENTED, MANUAL + "9", harmful=True,
                         warning="It moves the beam landing, which sets the color purity across the screen."),
        "degauss": Write(degauss_write, DOCUMENTED, MANUAL + "6", harmful=True,
                         warning="It fires the degauss coil. Repeating it soon can overheat the circuit."),
        "save": Write(lambda *items: bytes((0x45, 0x04, combine(items))), DOCUMENTED, MANUAL + "8", harmful=True,
                      warning="It overwrites what the monitor keeps in nonvolatile memory."),
        "reset": Write(reset_write, DOCUMENTED, MANUAL + "9-10", harmful=True,
                       warning="It replaces the stored calibration and settings with the factory's. "
                               "The old values are lost."),
    },
    inputs=Input,
    scan_modes=(ScanMode.NORMAL, ScanMode.UNDERSCAN),
    picture=dict.fromkeys(SUB_CONTROLS, PERCENT),
    pause_after_nak=0.02,  # p. 4 asks for more than 10 ms.
)


class PVM20M7MDE(Monitor):
    """Sony PVM-20M7MDE. From Sony's manual, untested.

    The picture settings are the manual's sub controls, 0 to 100. In LOCAL the monitor
    refuses everything but the remote status with NAK 00 (p. 12).
    """

    model = MODEL

    def get_scan_mode(self) -> Observation[ScanMode | None]:
        """The scan mode, or None for a code that the manual doesn't list."""
        return self._read("scan")

    def set_scan_mode(self, mode: ScanMode) -> Change[ScanMode]:
        """Set normal scan or underscan. This model has no overscan."""
        encode = self._scan_encoder(mode)
        with self._lock:
            status, acknowledged = self._change(encode(mode), mode, mode, self.get_scan_mode)
            return Change(mode, status, acknowledged)

    def set_tally(self, enabled: bool) -> Change[bool]:
        """Switch the tally. The monitor writes each change to its nonvolatile memory.

        Nothing reads the tally back, so `serially_reported` is None. The tally pin of the
        RS-232C connector has priority over this command (p. 6).
        """
        if type(enabled) is not bool:
            raise TypeError("enabled must be a bool")
        return self._send(self._encoder("tally", enabled)(enabled), enabled)

    def get_white_balance(self) -> Observation[dict[WhiteBalance, int]]:
        return self._read("white_balance")

    def set_white_balance(self, item: WhiteBalance, value: int) -> Change[int]:
        """Set one user white balance item, 0 to 255. Safe mode refuses this."""
        if not isinstance(item, WhiteBalance):
            raise TypeError("item must be a WhiteBalance")
        return self._set_value("white_balance", value, BYTE,
                               lambda: self.get_white_balance().map(lambda found: found[item]), item)

    def get_landing(self) -> Observation[int]:
        return self._read("landing")

    def set_landing(self, value: int) -> Change[int]:
        """Set the beam landing, 0 to 100. The factory's value is 50. Safe mode refuses this."""
        return self._set_value("landing", value, PERCENT, self.get_landing)

    def degauss(self) -> Change[bool]:
        """Degauss once. Safe mode refuses this."""
        return self._send(self._encoder("degauss")(), True)

    def save(self, *items: Saved) -> Change[tuple[Saved, ...]]:
        """Store the current values in nonvolatile memory. Safe mode refuses this."""
        return self._store("save", Saved, items)

    def reset(self, *items: Restored) -> Change[tuple[Restored, ...]]:
        """Restore the factory's values. The stored ones are lost. Safe mode refuses this."""
        return self._store("reset", Restored, items)

    def _store(self, name: str, kind: type[IntEnum], items: tuple[IntEnum, ...]) -> Change:
        if not items:
            raise ValueError(f"Name what to {name}")
        if not all(isinstance(item, kind) for item in items):
            raise TypeError(f"Each item must be a {kind.__name__}")
        return self._send(self._encoder(name)(*items), items)

    @classmethod
    def add_commands(cls, add: Callable[..., None]) -> None:
        balance, saved, restored = by_name(WhiteBalance), by_name(Saved), by_name(Restored)
        value = ("value", {"type": int})
        add("white-balance get", None, "Read the user white balance",
            lambda monitor, args: monitor.get_white_balance())
        add("white-balance set", "white_balance", "Set a user white balance item, 0 to 255",
            lambda monitor, args: monitor.set_white_balance(balance[args.item], args.value),
            ("item", {"choices": balance}), value)
        add("landing get", None, "Read the beam landing", lambda monitor, args: monitor.get_landing())
        add("landing set", "landing", "Set the beam landing, 0 to 100",
            lambda monitor, args: monitor.set_landing(args.value), value)
        add("degauss", "degauss", "Degauss once", lambda monitor, args: monitor.degauss())
        add("save", "save", "Store current values in nonvolatile memory",
            lambda monitor, args: monitor.save(*(saved[item] for item in args.items)),
            ("items", {"choices": saved, "nargs": "+"}))
        add("reset", "reset", "Restore the factory's values",
            lambda monitor, args: monitor.reset(*(restored[item] for item in args.items)),
            ("items", {"choices": restored, "nargs": "+"}))
