"""Thread-safe, readback-verified control of the monitor that a model declares."""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Iterator
from datetime import datetime, timezone
from enum import Enum
from math import isfinite
from threading import RLock
from time import monotonic, sleep
from typing import Any, ClassVar, Self, TypeVar

from .common import rgb_configuration
from .declaration import Evidence, Model
from .exceptions import (
    NegativeAcknowledgement, ProtocolError, PVMError, ResponseTimeout, SafeModeError, TransportError,
    UncertainWriteError, UnexpectedResponse, UnsupportedOperation, UnsupportedValue, UnverifiedWrite,
    VerificationError,
)
from .protocol import ACK, NAK, Frame, FrameReader, build_frame
from .transport import SerialTransport, Transport
from .types import (
    Capabilities, Change, InputStatus, Observation, PictureControl, PictureLimits, RemoteStatus, RGBConfiguration,
    ScanMode, Status, SwitchStatus,
)

LOGGER = logging.getLogger(__name__)
T = TypeVar("T")
U = TypeVar("U")


def relative_steps(model: Model, control: PictureControl, current: int, target: int) -> Iterator[int]:
    """The steps from one picture value to another, on a model that takes relative steps."""
    most = model.picture[control].max_step
    while current != target:
        waypoint = 0 if current * target < 0 and control not in model.picture_across_zero else target
        delta = max(-most, min(most, waypoint - current))
        yield delta
        current += delta


class Monitor:
    """One monitor connection. Use one instance and one controller per port.

    A subclass declares its `model`. The methods here work from that declaration, and
    raise UnsupportedOperation for what it leaves out. A subclass adds or replaces a method
    where its monitor works differently.
    """

    model: ClassVar[Model]
    Input: ClassVar[type[Enum] | None]
    capabilities: ClassVar[Capabilities]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        model = cls.model
        cls.Input = model.inputs
        if "capabilities" not in vars(cls):
            cls.capabilities = Capabilities(
                f"Sony {model.name}", tuple(model.inputs or ()), model.scan_modes, "tally" in model.writes,
                tuple(model.picture.items()),
            )

    @classmethod
    def add_commands(cls, add: Callable[..., None]) -> None:
        """Add this model's own subcommands to the command line. cli.py describes `add`."""

    def __init__(
        self,
        port: str | None = None,
        *,
        timeout: float = 1.0,
        write_timeout: float = 1.0,
        transport: Transport | None = None,
        allow_unverified: Collection[str] = (),
        safe_mode: bool = True,
    ) -> None:
        if not isfinite(timeout) or timeout <= 0 or not isfinite(write_timeout) or write_timeout <= 0:
            raise ValueError("Timeouts must be finite and greater than zero")
        if isinstance(allow_unverified, str):
            raise TypeError("allow_unverified must be a collection of operation names")
        unknown = set(allow_unverified) - set(self.model.writes)
        if unknown:
            raise ValueError(f"{self.model.name} has no write named {', '.join(sorted(unknown))}. "
                             f"Its writes are: {', '.join(self.model.writes)}")
        self.safe_mode = safe_mode
        if transport is None:
            if port is None:
                raise ValueError("Provide a serial port or an injected transport")
            transport = SerialTransport(port, write_timeout, self.model.serial)
        elif port is not None:
            raise ValueError("Provide a serial port or an injected transport")
        self.timeout = timeout
        self.allow_unverified = frozenset(allow_unverified)
        self._transport = transport
        self._lock = RLock()
        self._open = False
        self._quiet_until = 0.0

    @property
    def safe_mode(self) -> bool:
        """While True, writes that the model marks as harmful are refused. On by default.

        It applies to this object only, and says nothing about whether a write was ever
        tried: an unverified one still needs `allow_unverified`.
        """
        return self._safe_mode

    @safe_mode.setter
    def safe_mode(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise TypeError("safe_mode must be a bool")
        self._safe_mode = enabled

    def open(self) -> Self:
        with self._lock:
            if not self._open:
                self._transport.open()
                self._open = True
        return self

    def close(self) -> None:
        with self._lock:
            if self._open:
                self._open = False
                self._transport.close()

    def __enter__(self) -> Self:
        return self.open()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        try:
            self.close()
        except TransportError:
            if exc_value is None:
                raise
            LOGGER.exception("Serial close failed while handling another exception")

    def _exchange(
        self, request: bytes, expected: int, *, length: int | None = None, prefix: bytes = b"",
    ) -> Frame:
        if not self._open:
            raise TransportError("Monitor connection is closed")
        model = self.model
        raw = build_frame(model.monitor_address, model.controller_address, request[0], request[1:])
        quiet = self._quiet_until - monotonic()
        if quiet > 0:
            sleep(quiet)
        LOGGER.debug("Sending PVM packet", extra={"direction": "tx", "packet_hex": raw.hex(" ")})
        self._transport.write(raw)

        reader = FrameReader()
        deadline = monotonic() + self.timeout
        last_error: ProtocolError | None = None
        while True:
            try:
                frame = reader.pop()
                if frame is not None:
                    LOGGER.debug("Received PVM packet", extra={
                        "direction": "rx", "packet_hex": frame.raw.hex(" "),
                    })
                    if (frame.destination, frame.source) != (model.controller_address, model.monitor_address):
                        raise UnexpectedResponse("Unexpected response addresses", frame.raw)
                    if frame.command == NAK and len(frame.data) == 1:
                        self._pause(model.pause_after_nak)
                        raise NegativeAcknowledgement(request, frame)
                    if frame.command != expected:
                        raise UnexpectedResponse(f"Expected reply 0x{expected:02X}", frame.raw)
                    if ((length is not None and len(frame.data) != length)
                            or not frame.data.startswith(prefix)):
                        raise UnexpectedResponse("Unexpected response data", frame.raw)
                    return frame
            except ProtocolError as exc:
                if last_error is None:
                    last_error = exc
                LOGGER.debug("Discarding PVM response: %s", exc, extra={
                    "direction": "rx", "packet_hex": exc.raw.hex(" "),
                })
                continue

            remaining = deadline - monotonic()
            if remaining <= 0:
                if reader.discard_incomplete_start():
                    continue
                if last_error is not None:
                    raise last_error
                raise ResponseTimeout(f"No complete reply for {request.hex(' ')}")
            reader.feed(self._transport.read(1, remaining))

    def _pause(self, seconds: float) -> None:
        """Send nothing for this long. The next exchange waits out what is left of it."""
        if seconds:
            self._quiet_until = monotonic() + seconds

    def flush(self) -> None:
        """Drop input that nobody has read, such as a late reply. No other method does this."""
        with self._lock:
            if not self._open:
                raise TransportError("Monitor connection is closed")
            self._transport.flush()

    def _read(self, name: str) -> Observation[Any]:
        """Make one of the model's reads."""
        read = self.model.reads.get(name)
        if read is None:
            raise UnsupportedOperation(f"{self.model.name} has no {name!r} read")
        with self._lock:
            frame = self._exchange(read.request, read.request[0] + self.model.reply_offset,
                                   length=read.length, prefix=read.prefix)
            return Observation(read.decode(frame.data), frame.raw, datetime.now(timezone.utc))

    def _encoder(self, name: str, value: object = None) -> Callable[..., bytes]:
        """The encoder of one of the model's writes, if the caller may write `value`.

        Every write goes through here, before any byte is sent.
        """
        write = self.model.writes.get(name)
        if write is None:
            raise UnsupportedOperation(f"{self.model.name} has no {name!r} write")
        if write.harmful and self.safe_mode:
            raise SafeModeError(self.model.name, name, write.warning)
        evidence = write.evidence_for(value)
        if evidence is not Evidence.VERIFIED and name not in self.allow_unverified:
            raise UnverifiedWrite(self.model.name, name, value, evidence, write.warning)
        return write.encode

    def _send(self, request: bytes, requested: T, *, pause: float = 0.0) -> Change[T]:
        """Send a write that the monitor can only acknowledge, because nothing reads it back."""
        with self._lock:
            if not self._open:
                raise TransportError("Monitor connection is closed")
            try:
                self._exchange(request, ACK, length=0)
            except (ResponseTimeout, TransportError, ProtocolError) as exc:
                self._pause(pause)
                raise UncertainWriteError(requested, request, write_error=exc) from exc
            self._pause(pause)
            return Change(requested, None, True)

    def _set_value(
        self, name: str, value: int, limits: PictureLimits, readback: Callable[[], Observation[int]],
        *item: Any,
    ) -> Change[int]:
        """Write one number within its limits and confirm it. `item` says which one, if there are several."""
        if type(value) is not int or not limits.minimum <= value <= limits.maximum:
            what = item[0].name.lower() if item else name
            raise UnsupportedValue(f"{what} must be an integer in [{limits.minimum}, {limits.maximum}]")
        encode = self._encoder(name, *item)
        with self._lock:
            status, acknowledged = self._change(encode(*item, value), value, value, readback)
            return Change(value, status, acknowledged)

    def _change(
        self,
        request: bytes,
        requested: object,
        expected: T,
        readback: Callable[[], Observation[T]],
    ) -> tuple[Observation[T], bool]:
        # A positive ACK for any write looks the same. Readback confirms the result.
        if not self._open:
            raise TransportError("Monitor connection is closed")
        write_error: PVMError | None = None
        try:
            self._exchange(request, ACK, length=0)
        except (ResponseTimeout, TransportError, ProtocolError) as exc:
            write_error = exc
        try:
            observed = readback()
        except PVMError as exc:
            raise UncertainWriteError(requested, request, write_error=write_error) from exc
        if observed.value != expected:
            if write_error is not None:
                raise UncertainWriteError(
                    requested, request, observed, write_error=write_error,
                ) from write_error
            raise VerificationError(requested, expected, observed)
        return observed, write_error is None

    def inquire(self, request: bytes) -> Observation[Frame]:
        """Send one of the model's declared inquiries and return its reply undecoded.

        Every other request is refused, because it could be a write.
        """
        if not isinstance(request, bytes):
            raise TypeError("request must be bytes")
        if request not in self.model.inquiries:
            raise UnsupportedValue(f"{self.model.name} declares no inquiry {request.hex(' ').upper() or '(empty)'}")
        with self._lock:
            frame = self._exchange(request, request[0] + self.model.reply_offset)
            return Observation(frame, frame.raw, datetime.now(timezone.utc))

    def get_input(self) -> Observation[InputStatus]:
        return self._read("input")

    def set_input(self, selected: Enum) -> Change[Enum]:
        if self.model.inputs is None:
            raise UnsupportedOperation(f"{self.model.name} has no inputs")
        if not isinstance(selected, self.model.inputs):
            raise TypeError("selected must be an Input")
        encode = self._encoder("input", selected)
        with self._lock:
            status, acknowledged = self._change(
                encode(selected), selected, InputStatus(selected, int(selected.value)), self.get_input,
            )
            return Change(selected, status.map(lambda value: selected), acknowledged)

    def get_remote_status(self) -> Observation[RemoteStatus]:
        return self._read("remote")

    def get_switches(self) -> Observation[SwitchStatus]:
        return self._read("switches")

    def get_status(self) -> Status:
        with self._lock:
            return Status(*(self._read(name) if name in self.model.reads else None
                            for name in ("remote", "input", "switches")))

    def set_tally(self, enabled: bool) -> Change[bool]:
        if type(enabled) is not bool:
            raise TypeError("enabled must be a bool")
        encode = self._encoder("tally", enabled)
        with self._lock:
            status, acknowledged = self._change(
                encode(enabled), enabled, enabled,
                lambda: self.get_switches().map(lambda value: value.tally),
            )
            return Change(enabled, status, acknowledged)

    def get_scan_mode(self) -> Observation[ScanMode | None]:
        """The scan mode, or None when both scan switches are on."""
        return self.get_switches().map(lambda value: value.scan_mode)

    def _scan_encoder(self, mode: ScanMode) -> Callable[..., bytes]:
        if not isinstance(mode, ScanMode):
            raise TypeError("mode must be a ScanMode")
        if mode not in self.model.scan_modes:
            raise UnsupportedOperation(f"{self.model.name} has no {mode} mode")
        return self._encoder("scan", mode)

    def set_scan_mode(self, mode: ScanMode) -> Change[ScanMode]:
        """Turn the opposing scan switch off and confirm that before setting the requested one."""
        encode = self._scan_encoder(mode)
        final = ScanMode.UNDERSCAN if mode is ScanMode.UNDERSCAN else ScanMode.OVERSCAN
        opposing = ScanMode.OVERSCAN if mode is ScanMode.UNDERSCAN else ScanMode.UNDERSCAN
        with self._lock:
            _, disabled_ack = self._change(
                encode(opposing, False), mode, False,
                lambda: self.get_switches().map(lambda value: getattr(value, opposing.value)),
            )
            status, final_ack = self._change(
                encode(final, mode is not ScanMode.NORMAL), mode, mode, self.get_scan_mode,
            )
            return Change(mode, status, disabled_ack and final_ack)

    def get_rgb_configuration(self) -> Observation[RGBConfiguration]:
        return self._read("rgb")

    def set_rgb_configuration(self, raw: int) -> Change[int]:
        """Write the whole RGB byte: signal and sync, for RGB A and for RGB B."""
        if type(raw) is not int or not 0 <= raw <= 0xFF:
            raise UnsupportedValue("The RGB configuration is one byte")
        encode = self._encoder("rgb", raw)
        with self._lock:
            status, acknowledged = self._change(
                encode(raw), raw, rgb_configuration(raw), self.get_rgb_configuration,
            )
            return Change(raw, status.map(lambda value: value.raw), acknowledged)

    def get_picture_settings(self) -> Observation[Any]:
        """All picture values. Index the result's value with a PictureControl."""
        return self._read("picture")

    def set_picture(self, control: PictureControl, target: int) -> Change[int]:
        """Set one picture value, in relative steps on a model that works that way."""
        if not isinstance(control, PictureControl):
            raise TypeError("control must be a PictureControl")
        limits = self.model.picture.get(control)
        if limits is None:
            raise UnsupportedOperation(f"{self.model.name} has no {control.value} control")

        def read_steps() -> Observation[int | None]:
            return self.get_picture_settings().map(lambda settings: settings[control].steps)

        if limits.max_step is None:
            return self._set_value("picture", target, limits, read_steps, control)
        if type(target) is not int or not limits.minimum <= target <= limits.maximum:
            raise UnsupportedValue(
                f"{control.value} target must be an integer in [{limits.minimum}, {limits.maximum}]",
            )
        encode = self._encoder("picture", control)
        with self._lock:
            state = read_steps()
            current = state.value
            if current is None or not limits.minimum <= current <= limits.maximum:
                raise UnsupportedValue(f"{control.value} starting value is outside the tested envelope")
            acknowledgements = True
            for delta in relative_steps(self.model, control, current, target):
                state, acknowledged = self._change(
                    encode(control, delta), target, current + delta, read_steps,
                )
                current += delta
                acknowledgements &= acknowledged
            return Change(target, state.map(lambda value: target), acknowledgements)

    def set_chroma(self, target: int) -> Change[int]:
        return self.set_picture(PictureControl.CHROMA, target)

    def set_phase(self, target: int) -> Change[int]:
        return self.set_picture(PictureControl.PHASE, target)

    def set_brightness(self, target: int) -> Change[int]:
        return self.set_picture(PictureControl.BRIGHTNESS, target)

    def set_aperture(self, target: int) -> Change[int]:
        return self.set_picture(PictureControl.APERTURE, target)

    def set_contrast(self, target: int) -> Change[int]:
        return self.set_picture(PictureControl.CONTRAST, target)

    def set_volume(self, target: int) -> Change[int]:
        return self.set_picture(PictureControl.VOLUME, target)
