"""Sony PVM-1953MD. Verified on hardware.

One monitor was tested. research/evidence-index.md links each claim to its capture.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, IntEnum

from ..common import (
    by_name, decode_rgb, decode_switches, enum_or_none, input_write, rgb_configuration, rgb_write, scan_write,
    tally_write,
)
from ..declaration import Evidence, Model, Read, SerialSettings, Write
from ..exceptions import UnsupportedValue
from ..monitor import Monitor
from ..protocol import Frame
from ..types import (
    Capabilities as SharedCapabilities, Change, InputStatus, Observation, PictureControl, PictureLimits,
    PictureValue, RemoteStatus, RGBConfiguration, ScanMode, SignalType, SyncMode,
)


class Input(IntEnum):
    LINE_A = 0x00
    LINE_B = 0x20
    RGB_A = 0x40
    RGB_B = 0x60


class RemoteMode(IntEnum):
    REMOTE_AND_LOCAL = 0x12
    LOCAL = 0x22


class ExperimentalInquiry(Enum):
    """Read-only inquiries with unresolved or incomplete meanings."""

    INPUT_03 = bytes.fromhex("60 03")
    INPUT_ALL = bytes.fromhex("60 FF")
    LEVEL_04 = bytes.fromhex("61 04")
    REPLY_7B = bytes.fromhex("6B")
    REPLY_7B_95 = bytes.fromhex("6B 95")
    REPLY_7C = bytes.fromhex("6C")
    STATUS_11 = bytes.fromhex("6D 11")
    STATUS_ALL = bytes.fromhex("6D FF")


@dataclass(frozen=True, slots=True)
class PictureSettings:
    chroma: PictureValue
    phase: PictureValue
    brightness: PictureValue
    aperture: PictureValue
    contrast: PictureValue
    volume: PictureValue

    def __getitem__(self, control: PictureControl) -> PictureValue:
        return getattr(self, control.value)


@dataclass(frozen=True, slots=True)
class Capabilities(SharedCapabilities):
    rgb_a_write_states: tuple[tuple[SignalType, SyncMode], ...]
    rgb_b_write: bool  # Of a method for RGB B alone. set_rgb_configuration() writes both.
    geometry_write: bool


@dataclass(frozen=True, slots=True)
class PictureRegister:
    selector: int
    offset: int   # Of its word in the reply's data.
    neutral: int  # The word observed at zero steps.
    limits: PictureLimits


# The limits are the ends that were tried, which are the ends of the monitor's own menu. Only
# brightness goes one further there, to -128.
PICTURE_REGISTERS = {
    PictureControl.CHROMA: PictureRegister(0x01, 1, 0x0800, PictureLimits(-128, 127, 127)),
    PictureControl.PHASE: PictureRegister(0x02, 3, 0x0800, PictureLimits(-128, 127, 127)),
    PictureControl.BRIGHTNESS: PictureRegister(0x04, 5, 0x0800, PictureLimits(-127, 127, 127)),
    PictureControl.APERTURE: PictureRegister(0x08, 7, 0x0000, PictureLimits(0, 255, 127)),
    PictureControl.CONTRAST: PictureRegister(0x10, 9, 0x0800, PictureLimits(-128, 127, 127)),
    PictureControl.VOLUME: PictureRegister(0x80, 11, 0x0000, PictureLimits(0, 255, 127)),
}

RGB_A_STATES = (
    (SignalType.RGB, SyncMode.INTERNAL),
    (SignalType.COMPONENT, SyncMode.INTERNAL),
    (SignalType.COMPONENT, SyncMode.EXTERNAL),
)


def input_status(data: bytes) -> InputStatus:
    return InputStatus(enum_or_none(Input, data[1]), data[1])


def remote_status(data: bytes) -> RemoteStatus:
    return RemoteStatus(enum_or_none(RemoteMode, data[0]), data[0])


def picture_settings(data: bytes) -> PictureSettings:
    values = {}
    for control, register in PICTURE_REGISTERS.items():
        raw = int.from_bytes(data[register.offset:register.offset + 2], "big")
        steps, remainder = divmod(raw - register.neutral, 16)
        values[control.value] = PictureValue(raw, steps if remainder == 0 else None)
    return PictureSettings(**values)


def relative_write(control: PictureControl, delta: int) -> bytes:
    register = PICTURE_REGISTERS[control]
    if type(delta) is not int or not 0 < abs(delta) <= register.limits.max_step:
        raise ValueError(f"Unsupported relative step for {control.value}: {delta!r}")
    encoded = (delta * 16) & 0x0FFF
    return bytes((0x47, register.selector)) + encoded.to_bytes(2, "big")


VERIFIED = Evidence.VERIFIED
_CONTROL = "research/captures/pvm_control_test_20261212_215407.json"
_REMOTE = "research/captures/pvm_geometry_probe_20261216_135224.json and _135902.json"
_SWITCH = "research/captures/pvm_switch_test_20261212_215802.json"
_RGB = "research/captures/pvm_rgb_type_test_20261216_142922.json and pvm_rgb_write_test_20261216_141706.json"
_PICTURE = "research/evidence-index.md, the brightness and picture control runs"

MODEL = Model(
    names=("PVM-1953MD",),
    serial=SerialSettings(baudrate=9600, bytesize=8, parity="E", stopbits=1),
    monitor_address=0x01,
    controller_address=0x41,
    reply_offset=0x10,
    reads={
        "input": Read(b"\x60\x01", input_status, VERIFIED, _CONTROL, length=15),
        "remote": Read(b"\x6e", remote_status, VERIFIED, _REMOTE, length=1),
        "switches": Read(b"\x6d\x80", decode_switches, VERIFIED, _SWITCH, length=2, prefix=b"\x80"),
        "rgb": Read(b"\x6d\x10", decode_rgb, VERIFIED, _RGB, length=2, prefix=b"\x10"),
        "picture": Read(b"\x62\x01", picture_settings, VERIFIED, _PICTURE, length=13, prefix=b"\x01"),
    },
    writes={
        "input": Write(input_write, VERIFIED, _CONTROL),
        "tally": Write(tally_write, VERIFIED, _SWITCH),
        "scan": Write(scan_write, VERIFIED, _SWITCH),
        "picture": Write(relative_write, VERIFIED, _PICTURE),
        "rgb_a": Write(rgb_write, VERIFIED, _RGB),
        "rgb": Write(rgb_write, VERIFIED, _RGB, values=frozenset((0x65, 0x69, 0x6A))),
    },
    inputs=Input,
    scan_modes=tuple(ScanMode),
    picture={control: register.limits for control, register in PICTURE_REGISTERS.items()},
    picture_across_zero=frozenset((PictureControl.BRIGHTNESS, PictureControl.CONTRAST)),
    diagnostics=ExperimentalInquiry,
)


class PVM1953MD(Monitor):
    """Sony PVM-1953MD. Verified on hardware."""

    model = MODEL
    capabilities = Capabilities(
        "Sony PVM-1953MD", tuple(Input), tuple(ScanMode), True, tuple(MODEL.picture.items()),
        RGB_A_STATES, False, False,
    )

    def set_rgb_a_configuration(self, signal: SignalType, sync: SyncMode) -> Change[RGBConfiguration]:
        """Change RGB A one field at a time, through the tested states, and keep RGB B's bits."""
        if not isinstance(signal, SignalType) or not isinstance(sync, SyncMode):
            raise TypeError("signal and sync must be SignalType and SyncMode")
        target = (signal, sync)
        if target not in RGB_A_STATES:
            raise UnsupportedValue("RGB A supports RGB/internal, component/internal and component/external")
        encode = self._encoder("rgb_a", f"{signal.name}/{sync.name}")
        with self._lock:
            status = self.get_rgb_configuration()
            baseline = status.value.a
            current = (baseline.signal, baseline.sync)
            if current not in RGB_A_STATES:
                raise UnsupportedValue(f"RGB A source configuration is unverified: {current!r}")
            upper = status.value.raw & 0xF0
            desired = rgb_configuration(upper | signal << 2 | sync)
            transitions = [target] if current != target else []
            if baseline.signal != signal and baseline.sync != sync:
                transitions.insert(0, (SignalType.COMPONENT, SyncMode.INTERNAL))
            acknowledgements = True
            for next_signal, next_sync in transitions:
                raw = upper | next_signal << 2 | next_sync
                status, acknowledged = self._change(
                    encode(raw), desired, rgb_configuration(raw), self.get_rgb_configuration,
                )
                acknowledgements &= acknowledged
            return Change(desired, status, acknowledgements)

    @classmethod
    def add_commands(cls, add: Callable[..., None]) -> None:
        signals, syncs = by_name(SignalType), by_name(SyncMode)
        add("rgb set-a", "rgb_a", "Set RGB A's signal and sync, and keep RGB B's",
            lambda monitor, args: monitor.set_rgb_a_configuration(signals[args.signal], syncs[args.sync]),
            ("signal", {"choices": signals}), ("sync", {"choices": syncs}))


def inquire(monitor: PVM1953MD, inquiry: ExperimentalInquiry) -> Observation[Frame]:
    """Send an experimental inquiry and return the complete matching frame undecoded."""
    if not isinstance(inquiry, ExperimentalInquiry):
        raise TypeError("inquiry must be an ExperimentalInquiry")
    return monitor.inquire(inquiry.value)
