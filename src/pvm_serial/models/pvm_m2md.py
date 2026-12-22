"""Sony PVM-14M2MD and PVM-20M2MD, in their U, E and A versions. From Sony's manual, untested.

Page numbers are those of the Interface Manual for Programmers, 3-861-699-11(1).
docs/models/m2md.md lists where that manual contradicts itself, and which reading is used here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum

from ..common import (
    PICTURE_BITS, RGB_BYTES, WhiteBalance, by_name, combine, decode_rgb, decode_switches, degauss_write,
    enum_or_none, input_write, rgb_write, scan_write, sub_control_write, tally_write,
)
from ..declaration import Evidence, Model, Read, SerialSettings, Write
from ..exceptions import UnsupportedOperation, UnsupportedValue
from ..monitor import Monitor
from ..types import Change, InputStatus, Observation, PictureControl, PictureLimits, PictureValue, RemoteStatus, ScanMode


class Input(IntEnum):
    LINE_A = 0x00
    LINE_B = 0x20
    RGB_A = 0x40
    RGB_B = 0x60
    SPLIT = 0x80


class RemoteMode(IntEnum):
    """Who controls the monitor. RemoteStatus.code has the whole byte."""

    REMOTE = 0b01
    LOCAL = 0b10


class Saved(IntEnum):
    """What save() can store. Each value holds the command's last three bytes."""

    SELECTABLE = 0x000100  # The input configuration and the menu.
    WHITE_BALANCE = 0x000200
    SPLIT_PHASE = 0x800008
    CHROMA_SETUP = 0x800010
    PRESET = 0x800020
    SUB_CONTROL = 0x800040
    V_HOLD = 0x800080


@dataclass(frozen=True, slots=True)
class WhiteBalanceSettings:
    low_range: bool | None  # True for 3200 to 5000 K, False for 5000 to 10000 K.
    values: dict[WhiteBalance, int]


# The order of the preset words. The bits on p. 9 put aperture before contrast. The list on
# p. 14 puts contrast before aperture.
PRESET_ORDER = tuple(PictureControl)
SUB_CONTROL_ORDER = (PictureControl.BRIGHTNESS, PictureControl.CHROMA, PictureControl.PHASE, PictureControl.CONTRAST)
BYTE = PictureLimits(0, 255, None)
TEN_BITS = PictureLimits(0, 1023, None)
PERCENT = PictureLimits(0, 100, None)
SAVE_SECONDS = 10.0


def _word(data: bytes, index: int) -> int:
    return int.from_bytes(data[1 + 2 * index:3 + 2 * index], "big")


def input_status(data: bytes) -> InputStatus:
    code = data[1] & 0xE0
    return InputStatus(enum_or_none(Input, code), code)


def remote_status(data: bytes) -> RemoteStatus:
    return RemoteStatus(enum_or_none(RemoteMode, data[0] >> 4 & 3), data[0])


def preset(data: bytes) -> dict[PictureControl, PictureValue]:
    return {control: PictureValue(_word(data, index), _word(data, index) >> 4 & 0xFF)
            for index, control in enumerate(PRESET_ORDER)}


def preset_write(control: PictureControl, value: int) -> bytes:
    return bytes((0x41, 0x01, PICTURE_BITS[control])) + (value << 4).to_bytes(2, "big")


def preset_adjust(control: PictureControl, change: int) -> bytes:
    return bytes((0x47, PICTURE_BITS[control], 0x00, change & 0xFF))


def sub_controls(data: bytes) -> dict[PictureControl, int]:
    return dict(zip(SUB_CONTROL_ORDER, data, strict=True))


def white_balance(data: bytes) -> WhiteBalanceSettings:
    return WhiteBalanceSettings(
        {0b10: True, 0b01: False}.get(data[0] >> 6),
        {item: _word(data, index) >> 2 & 0x3FF for index, item in enumerate(WhiteBalance)},
    )


def white_balance_write(low_range: bool, item: WhiteBalance, value: int) -> bytes:
    return bytes((0x40, 0x84 if low_range else 0x44, item)) + (value << 2).to_bytes(2, "big")


def save_write(*items: Saved) -> bytes:
    adjustable, selected, elements = combine(items).to_bytes(3, "big")
    return bytes((0x45, 0x02, adjustable, selected)) + (bytes((elements,)) if adjustable else b"")


def reset_write() -> bytes:
    # Every group, so that both readings of p. 11-12 give the same bytes.
    return bytes((0x4E, 0x1F, 0x77, 0x9F, 0x17))


DOCUMENTED = Evidence.DOCUMENTED
UNKNOWN = Evidence.UNKNOWN
MANUAL = "3-861-699-11, p. "

MODEL = Model(
    names=("PVM-14M2MDU", "PVM-14M2MDE", "PVM-14M2MDA", "PVM-20M2MDU", "PVM-20M2MDE", "PVM-20M2MDA"),
    serial=SerialSettings(baudrate=9600, bytesize=8, parity="E", stopbits=1),  # p. 2
    monitor_address=0x01,  # p. 3
    controller_address=0x41,  # p. 3 allows 41 to 7F.
    reply_offset=0x10,  # p. 5
    reads={
        "input": Read(b"\x60\x01", input_status, DOCUMENTED, MANUAL + "12-13", length=3, prefix=b"\x01"),
        "remote": Read(b"\x6e", remote_status, UNKNOWN,
                       MANUAL + "13 and 15 show a request without data. The table on p. 5 gives it one byte.",
                       length=1),
        "switches": Read(b"\x6d\x80", decode_switches, DOCUMENTED, MANUAL + "13-15", length=2, prefix=b"\x80"),
        "rgb": Read(b"\x6d\x10", decode_rgb, DOCUMENTED, MANUAL + "8 and 13-15", length=2, prefix=b"\x10"),
        "picture": Read(b"\x62\x01", preset, UNKNOWN,
                        MANUAL + "12 and 14 list contrast before aperture. The bits on p. 9 have aperture first.",
                        length=13, prefix=b"\x01"),
        "sub_control": Read(b"\x6b", sub_controls, DOCUMENTED, MANUAL + "12 and 14", length=4),
        "white_balance": Read(b"\x61\x04", white_balance, DOCUMENTED, MANUAL + "12 and 14", length=13),
        "v_hold": Read(b"\x6c", lambda data: data[0], DOCUMENTED, MANUAL + "13-14", length=1),
    },
    writes={
        "input": Write(input_write, DOCUMENTED, MANUAL + "6"),
        "tally": Write(tally_write, DOCUMENTED, MANUAL + "7"),
        "scan": Write(scan_write, DOCUMENTED, MANUAL + "7"),
        "rgb": Write(rgb_write, DOCUMENTED, MANUAL + "8", values=RGB_BYTES),
        "picture": Write(
            preset_write, DOCUMENTED, MANUAL + "9. Aperture and contrast have an unclear readback, p. 9 and 14.",
            values=frozenset(PictureControl) - {PictureControl.APERTURE, PictureControl.CONTRAST}),
        "preset_adjust": Write(preset_adjust, UNKNOWN,
                               MANUAL + "10-11 don't say how one step here relates to a preset value"),
        "sub_control": Write(sub_control_write, DOCUMENTED, MANUAL + "11"),
        "v_hold": Write(lambda value: bytes((0x4D, value)), DOCUMENTED, MANUAL + "11"),
        "white_balance": Write(white_balance_write, DOCUMENTED, MANUAL + "8-9", harmful=True,
                               warning="It changes the monitor's color calibration."),
        "degauss": Write(degauss_write, DOCUMENTED, MANUAL + "7", harmful=True,
                         warning="It fires the degauss coil, which must cool down before the next time."),
        "save": Write(save_write, DOCUMENTED, MANUAL + "10", harmful=True,
                      warning="It overwrites what the monitor keeps in nonvolatile memory."),
        "reset": Write(reset_write, DOCUMENTED, MANUAL + "11-12", harmful=True,
                       warning="It replaces the stored calibration and settings with the factory's. "
                               "The old values are lost."),
    },
    inputs=Input,
    scan_modes=tuple(ScanMode),
    picture=dict.fromkeys(PictureControl, BYTE),
    pause_after_nak=0.02,  # p. 3 asks for more than 10 ms.
)


class PVMM2MD(Monitor):
    """Sony PVM-14M2MD and PVM-20M2MD, versions U, E and A. From Sony's manual, untested.

    The picture settings are the manual's presets, 0 to 255. The monitor loses
    them when it goes from remote to local, unless they are saved. It ignores its front panel
    controls while it is controlled by this protocol (p. 9).
    """

    model = MODEL

    def adjust_preset(self, control: PictureControl, change: int) -> Change[int]:
        """Move a preset by a signed amount, -128 to 127. Read the presets to see the result.

        The manual doesn't give the size of a step, so nothing is confirmed.
        """
        if not isinstance(control, PictureControl):
            raise TypeError("control must be a PictureControl")
        if type(change) is not int or not -128 <= change <= 127 or change == 0:
            raise UnsupportedValue("change must be an integer from -128 to 127, and not 0")
        return self._send(self._encoder("preset_adjust", control)(control, change), change)

    def get_sub_controls(self) -> Observation[dict[PictureControl, int]]:
        return self._read("sub_control")

    def set_sub_control(self, control: PictureControl, value: int) -> Change[int]:
        """Set brightness, chroma, phase or contrast in the sub control menu, 0 to 100."""
        if not isinstance(control, PictureControl):
            raise TypeError("control must be a PictureControl")
        if control not in SUB_CONTROL_ORDER:
            raise UnsupportedOperation(f"{self.model.name} has no {control.value} sub control")
        return self._set_value("sub_control", value, PERCENT,
                               lambda: self.get_sub_controls().map(lambda found: found[control]), control)

    def get_v_hold(self) -> Observation[int]:
        return self._read("v_hold")

    def set_v_hold(self, value: int) -> Change[int]:
        """Set the vertical hold byte, 0 to 255. The manual gives no smaller range."""
        return self._set_value("v_hold", value, BYTE, self.get_v_hold)

    def get_white_balance(self) -> Observation[WhiteBalanceSettings]:
        return self._read("white_balance")

    def set_white_balance(self, item: WhiteBalance, value: int) -> Change[int]:
        """Set one user white balance item, 0 to 1023, in the color temperature range in use.

        Safe mode refuses this. It changes the volatile memory only, unless it is saved.
        """
        if not isinstance(item, WhiteBalance):
            raise TypeError("item must be a WhiteBalance")
        if type(value) is not int or not TEN_BITS.minimum <= value <= TEN_BITS.maximum:
            raise UnsupportedValue("value must be an integer in [0, 1023]")
        encode = self._encoder("white_balance", item)
        with self._lock:
            low_range = self.get_white_balance().value.low_range
            if low_range is None:
                raise UnsupportedValue("The monitor reported no color temperature range")
            status, acknowledged = self._change(
                encode(low_range, item, value), value, value,
                lambda: self.get_white_balance().map(lambda found: found.values[item]),
            )
            return Change(value, status, acknowledged)

    def degauss(self) -> Change[bool]:
        """Degauss once. Safe mode refuses this."""
        return self._send(self._encoder("degauss")(), True)

    def save(self, *items: Saved) -> Change[tuple[Saved, ...]]:
        """Store the current values in nonvolatile memory. Safe mode refuses this.

        The monitor needs about ten seconds, so the next command waits that long.
        """
        if not items:
            raise ValueError("Name what to save")
        if not all(isinstance(item, Saved) for item in items):
            raise TypeError("Each item must be a Saved")
        return self._send(self._encoder("save")(*items), items, pause=SAVE_SECONDS)

    def reset(self) -> Change[bool]:
        """Restore the factory's white balance, presets, sub controls, V hold and split phase.

        Safe mode refuses this. The manual is unclear about resetting one group, so this
        resets them all. The next command waits ten seconds.
        """
        return self._send(self._encoder("reset")(), True, pause=SAVE_SECONDS)

    @classmethod
    def add_commands(cls, add: Callable[..., None]) -> None:
        controls, balance, saved = by_name(PictureControl), by_name(WhiteBalance), by_name(Saved)
        value = ("value", {"type": int})
        add("preset-adjust", "preset_adjust", "Move a preset by a signed amount, without readback",
            lambda monitor, args: monitor.adjust_preset(controls[args.control], args.change),
            ("control", {"choices": controls}), ("change", {"type": int}))
        add("sub-control get", None, "Read the sub controls", lambda monitor, args: monitor.get_sub_controls())
        add("sub-control set", "sub_control", "Set a sub control, 0 to 100",
            lambda monitor, args: monitor.set_sub_control(controls[args.control], args.value),
            ("control", {"choices": by_name(SUB_CONTROL_ORDER)}), value)
        add("v-hold get", None, "Read the V hold byte", lambda monitor, args: monitor.get_v_hold())
        add("v-hold set", "v_hold", "Set the V hold byte, 0 to 255",
            lambda monitor, args: monitor.set_v_hold(args.value), value)
        add("white-balance get", None, "Read the user white balance",
            lambda monitor, args: monitor.get_white_balance())
        add("white-balance set", "white_balance", "Set a user white balance item, 0 to 1023",
            lambda monitor, args: monitor.set_white_balance(balance[args.item], args.value),
            ("item", {"choices": balance}), value)
        add("degauss", "degauss", "Degauss once", lambda monitor, args: monitor.degauss())
        add("save", "save", "Store current values in nonvolatile memory",
            lambda monitor, args: monitor.save(*(saved[item] for item in args.items)),
            ("items", {"choices": saved, "nargs": "+"}))
        add("reset", "reset", "Restore every group to the factory's values", lambda monitor, args: monitor.reset())
