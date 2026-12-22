"""Encodings that more than one model uses. A model module picks the ones that fit it."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from enum import Enum, IntEnum
from typing import TypeVar

from .types import PictureControl, RGBChannel, RGBConfiguration, ScanMode, SignalType, SwitchStatus, SyncMode

EnumType = TypeVar("EnumType", bound=IntEnum)

TALLY = 0x35
SCAN_SELECTORS = {ScanMode.OVERSCAN: 0x36, ScanMode.UNDERSCAN: 0x33}
DEGAUSS = 0x31
PICTURE_BITS = {
    PictureControl.CHROMA: 0x01, PictureControl.PHASE: 0x02, PictureControl.BRIGHTNESS: 0x04,
    PictureControl.APERTURE: 0x08, PictureControl.CONTRAST: 0x10, PictureControl.VOLUME: 0x80,
}


class WhiteBalance(IntEnum):
    """A white balance item. Each value is its bit."""

    RED_GAIN = 0x01
    GREEN_GAIN = 0x02
    BLUE_GAIN = 0x04
    RED_BIAS = 0x10
    GREEN_BIAS = 0x20
    BLUE_BIAS = 0x40


def enum_or_none(enum: type[EnumType], value: int) -> EnumType | None:
    try:
        return enum(value)
    except ValueError:
        return None


def combine(items: Collection[int]) -> int:
    """One number with the bits of every item."""
    found = 0
    for item in items:
        found |= item
    return found


def _rgb_channel(nibble: int) -> RGBChannel:
    signal = nibble >> 2
    sync = nibble & 3
    return RGBChannel(enum_or_none(SignalType, signal), enum_or_none(SyncMode, sync), signal, sync)


def rgb_configuration(raw: int) -> RGBConfiguration:
    return RGBConfiguration(_rgb_channel(raw & 0x0F), _rgb_channel(raw >> 4), raw)


# Every RGB byte whose four fields all have a meaning.
RGB_BYTES = frozenset(b_signal << 6 | b_sync << 4 | a_signal << 2 | a_sync
                      for b_signal in SignalType for b_sync in SyncMode
                      for a_signal in SignalType for a_sync in SyncMode)


def decode_rgb(data: bytes) -> RGBConfiguration:
    return rgb_configuration(data[1])


def decode_switches(data: bytes) -> SwitchStatus:
    return SwitchStatus(data[1])


def input_write(selected: IntEnum) -> bytes:
    return bytes((0x21, 0x80, selected, 0x00))


def switch_write(selector: int, enabled: bool) -> bytes:
    return bytes((0x29 if enabled else 0x2A, selector))


def tally_write(enabled: bool) -> bytes:
    return switch_write(TALLY, enabled)


def scan_write(mode: ScanMode, enabled: bool) -> bytes:
    return switch_write(SCAN_SELECTORS[mode], enabled)


def degauss_write() -> bytes:
    return switch_write(DEGAUSS, True)


def rgb_write(raw: int) -> bytes:
    return bytes((0x2F, raw))


def sub_control_write(control: PictureControl, value: int) -> bytes:
    return bytes((0x4C, PICTURE_BITS[control], value))


def enum_name(member: Enum) -> str:
    """How the command line writes an enum member."""
    return member.name.lower().replace("_", "-")


def by_name(enum: Iterable[Enum]) -> dict[str, Enum]:
    return {enum_name(member): member for member in enum}
