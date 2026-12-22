"""Errors raised by the driver."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .declaration import Evidence
    from .protocol import Frame
    from .types import Observation


class PVMError(Exception):
    """Base class for driver failures."""


class TransportError(PVMError):
    """The connection could not be opened, read, written or closed."""


class ResponseTimeout(PVMError, TimeoutError):
    """The response deadline elapsed without a complete matching frame."""


class ProtocolError(PVMError):
    """A frame or response violated the expected protocol."""

    def __init__(self, message: str, raw: bytes = b"") -> None:
        super().__init__(message)
        self.raw = raw


class ChecksumError(ProtocolError):
    """The received checksum was invalid."""


class UnexpectedResponse(ProtocolError):
    """A frame had the wrong addresses, command or data shape."""


NAK_REASONS = {
    0x80: "timeout", 0x40: "framing", 0x20: "overrun", 0x10: "parity", 0x04: "checksum", 0x01: "undefined message",
}


class NegativeAcknowledgement(PVMError):
    """The monitor returned a valid NAK. Error codes are retained verbatim."""

    def __init__(self, request: bytes, response: Frame) -> None:
        self.request = request
        self.response = response
        self.code: int = response.data[0]
        super().__init__(f"PVM returned NAK 0x{self.code:02X} for {request.hex(' ')}")

    @property
    def reasons(self) -> tuple[str, ...]:
        """The code's bits as Sony's manuals for the M2MD family and the PVM-20M7MDE name them.

        Empty for code 00, which the PVM-20M7MDE sends when it is in LOCAL.
        """
        return tuple(name for bit, name in NAK_REASONS.items() if self.code & bit)


class UnsupportedValue(PVMError, ValueError):
    """A requested or current value is outside the supported write policy."""


def _named(operation: str, value: object) -> str:
    if value is None:
        return operation
    return f"{operation} 0x{value:02X}" if type(value) is int else f"{operation} {getattr(value, 'name', value)}"


class UnverifiedWrite(UnsupportedValue):
    """Nobody has verified this write on this model, and the caller didn't allow it."""

    def __init__(self, model: str, operation: str, value: object, evidence: Evidence, warning: str) -> None:
        self.operation = operation
        self.value = value
        self.evidence = evidence
        super().__init__(" ".join(filter(None, (
            f"{model}: {_named(operation, value)} has not been verified on this model (evidence: {evidence}).",
            warning,
            f"To send it anyway, allow the unverified write {operation!r}.",
        ))))


class SafeModeError(PVMError):
    """The write could do harm, and safe mode is on."""

    def __init__(self, model: str, operation: str, warning: str) -> None:
        self.operation = operation
        self.reason = warning
        super().__init__(f"{model}: safe mode refused {operation}. {warning} "
                         "To allow it, set safe_mode = False on this monitor, or use --safe-mode off.")


class UnsupportedOperation(PVMError):
    """The model doesn't have this operation."""


class UnknownModel(PVMError, LookupError):
    """No installed package has a model with this name."""


class ModelLoadError(PVMError):
    """A model from another package could not be used."""


class VerificationError(PVMError):
    """A write was acknowledged but readback did not match the expected state."""

    def __init__(self, requested: object, expected: object, observed: Observation[object]):
        self.requested = requested
        self.expected = expected
        self.observed = observed
        super().__init__(f"Readback returned {observed.value!r}; expected {expected!r}")


class UncertainWriteError(PVMError):
    """The write outcome could not be confirmed through serial readback."""

    def __init__(
        self,
        requested: object,
        request: bytes,
        observed: Observation[object] | None = None,
        *,
        write_error: PVMError | None = None,
    ) -> None:
        self.requested = requested
        self.request = request
        self.observed = observed
        self.write_error = write_error
        detail = "no serial readback" if observed is None else f"readback was {observed.value!r}"
        super().__init__(f"Outcome of {request.hex(' ')} is uncertain ({detail})")
