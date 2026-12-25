"""What a model module declares: data about its monitor, and the evidence for it."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum, StrEnum
from typing import Generic, TypeVar

from .types import PictureControl, PictureLimits, ScanMode

T = TypeVar("T")


class Evidence(StrEnum):
    VERIFIED = "verified"      # Tried on a real monitor of this model.
    DOCUMENTED = "documented"  # Described by Sony for this model. Untested.
    UNKNOWN = "unknown"        # Assumed, or the manual is unclear. Untested.


@dataclass(frozen=True, slots=True)
class SerialSettings:
    """The port settings. Flow control is always off and RTS always on."""

    baudrate: int
    bytesize: int
    parity: str  # "N", "E" or "O"
    stopbits: int


@dataclass(frozen=True, slots=True)
class Read(Generic[T]):
    """An inquiry: its request, the shape of its reply, and how to decode the reply's data."""

    request: bytes
    decode: Callable[[bytes], T]
    evidence: Evidence
    source: str  # The capture, or the manual and page. For UNKNOWN, the reason.
    length: int | None = None
    prefix: bytes = b""


@dataclass(frozen=True, slots=True)
class Write:
    """A command: how to encode its request, and the evidence for it."""

    encode: Callable[..., bytes]
    evidence: Evidence
    source: str
    values: frozenset | None = None  # The evidence covers only these. The rest are UNKNOWN.
    warning: str = ""  # One line on what it can do to the monitor. Refusals and the CLI show it.
    harmful: bool = False  # Safe mode refuses it. Give the reason in `warning`.

    def __post_init__(self) -> None:
        if self.harmful and not self.warning:
            raise ValueError("A harmful write needs a warning that gives the reason")

    def evidence_for(self, value: object) -> Evidence:
        return self.evidence if self.values is None or value in self.values else Evidence.UNKNOWN


@dataclass(frozen=True, slots=True, kw_only=True)
class Model:
    """One declaration, for one model or for several that Sony documents together.

    docs/adding-a-model.md explains each field.
    """

    names: tuple[str, ...]
    serial: SerialSettings
    monitor_address: int
    controller_address: int
    reply_offset: int  # A reply's command is its request's command plus this.
    reads: Mapping[str, Read]
    writes: Mapping[str, Write] = field(default_factory=dict)
    inputs: type[Enum] | None = None  # Each value is the code that the input read reports.
    scan_modes: tuple[ScanMode, ...] = ()
    picture: Mapping[PictureControl, PictureLimits] = field(default_factory=dict)
    picture_across_zero: frozenset[PictureControl] = frozenset()  # One relative step may change the sign.
    diagnostics: type[Enum] | None = None  # Named inquiries whose replies aren't decoded.
    pause_after_nak: float = 0.0  # Seconds.

    @property
    def name(self) -> str:
        return self.names[0] if len(self.names) == 1 else f"{self.names[0]} family"

    @property
    def status(self) -> str:
        """What a user must know first. It follows from the evidence."""
        found = {entry.evidence for entry in (*self.reads.values(), *self.writes.values())}
        if found == {Evidence.VERIFIED}:
            return "Verified on hardware"
        if Evidence.VERIFIED in found:
            return "Partly verified on hardware"
        if Evidence.DOCUMENTED in found:
            return "From Sony's manual, untested"
        return "Assumed from a similar model, untested"

    @property
    def inquiries(self) -> frozenset[bytes]:
        """Every request that this model declares as read-only."""
        return frozenset((*(read.request for read in self.reads.values()),
                          *(inquiry.value for inquiry in self.diagnostics or ())))


def assumed_from(model: Model, name: str, reason: str) -> Model:
    """The same declaration for a similar model, with every operation UNKNOWN. Picture steps stop at zero."""
    unknown = {"evidence": Evidence.UNKNOWN, "source": reason}
    return replace(
        model, names=(name,), picture_across_zero=frozenset(),
        reads={key: replace(read, **unknown) for key, read in model.reads.items()},
        writes={key: replace(write, **unknown, values=None) for key, write in model.writes.items()},
    )
