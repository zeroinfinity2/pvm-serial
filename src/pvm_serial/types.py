"""Results and settings that the models share."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, IntEnum, StrEnum
from typing import ClassVar, Generic, TypeVar


class ScanMode(StrEnum):
    NORMAL = "normal"
    OVERSCAN = "overscan"
    UNDERSCAN = "underscan"


class SignalType(IntEnum):
    RGB = 1
    COMPONENT = 2


class SyncMode(IntEnum):
    INTERNAL = 1  # Sync on the green or Y signal.
    EXTERNAL = 2


class PictureControl(StrEnum):
    CHROMA = "chroma"
    PHASE = "phase"
    BRIGHTNESS = "brightness"
    APERTURE = "aperture"
    CONTRAST = "contrast"
    VOLUME = "volume"


@dataclass(frozen=True, slots=True)
class InputStatus:
    selected: Enum | None
    code: int


@dataclass(frozen=True, slots=True)
class RemoteStatus:
    mode: Enum | None
    code: int


@dataclass(frozen=True, slots=True)
class SwitchStatus:
    """The switch flags in one byte, at the same bits on every model known to have them."""

    flags: int

    TALLY: ClassVar[int] = 0x08
    OVERSCAN: ClassVar[int] = 0x04
    UNDERSCAN: ClassVar[int] = 0x02

    @property
    def tally(self) -> bool:
        return bool(self.flags & self.TALLY)

    @property
    def overscan(self) -> bool:
        return bool(self.flags & self.OVERSCAN)

    @property
    def underscan(self) -> bool:
        return bool(self.flags & self.UNDERSCAN)

    @property
    def scan_mode(self) -> ScanMode | None:
        """None when both scan flags are on."""
        if self.overscan and self.underscan:
            return None
        if self.overscan:
            return ScanMode.OVERSCAN
        return ScanMode.UNDERSCAN if self.underscan else ScanMode.NORMAL


@dataclass(frozen=True, slots=True)
class RGBChannel:
    signal: SignalType | None
    sync: SyncMode | None
    signal_bits: int
    sync_bits: int


@dataclass(frozen=True, slots=True)
class RGBConfiguration:
    a: RGBChannel
    b: RGBChannel
    raw: int


@dataclass(frozen=True, slots=True)
class PictureValue:
    raw: int
    steps: int | None


@dataclass(frozen=True, slots=True)
class PictureLimits:
    minimum: int
    maximum: int
    max_step: int | None  # The largest relative step. None: the monitor takes the value itself.


T_co = TypeVar("T_co", covariant=True)
U = TypeVar("U")


@dataclass(frozen=True, slots=True)
class Observation(Generic[T_co]):
    """A single serial snapshot with the complete packet and UTC timestamp."""

    value: T_co
    raw_packet: bytes
    observed_at: datetime

    def map(self, transform: Callable[[T_co], U]) -> Observation[U]:
        """The same snapshot with another value taken from it."""
        return Observation(transform(self.value), self.raw_packet, self.observed_at)


@dataclass(frozen=True, slots=True)
class Change(Generic[T_co]):
    requested: T_co
    serially_reported: Observation[T_co] | None  # None: the monitor has no readback for it.
    acknowledgements_complete: bool
    physically_verified: None = None


@dataclass(frozen=True, slots=True)
class Status:
    """A part is None when the model has no such read."""

    remote: Observation[RemoteStatus] | None
    input: Observation[InputStatus] | None
    switches: Observation[SwitchStatus] | None


@dataclass(frozen=True, slots=True)
class Capabilities:
    model: str
    inputs: tuple[Enum, ...]
    scan_modes: tuple[ScanMode, ...]
    tally: bool
    picture_limits: tuple[tuple[PictureControl, PictureLimits], ...]
