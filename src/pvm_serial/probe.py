"""Ask an untested monitor the PVM-1953MD's inquiries, and record its raw replies.

This gathers evidence for a new model. It sends only inquiries that a PVM-1953MD answered,
at that monitor's serial settings, and decodes nothing. Nobody can promise that another
model treats them all as harmless.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from time import monotonic, sleep

from .exceptions import ProtocolError
from .models.pvm_1953md import MODEL
from .protocol import FrameReader, build_frame
from .transport import SerialTransport, Transport

REPLY_SECONDS = 1.0
PAUSE_SECONDS = 0.05
SERIAL = MODEL.serial
# The remote status comes first: Sony's manuals say that a monitor always answers it.
INQUIRIES = tuple(sorted(MODEL.inquiries, key=lambda request: (request != b"\x6e", request)))


def packets(address: int, inquiries: tuple[bytes, ...] = INQUIRIES) -> tuple[bytes, ...]:
    return tuple(build_frame(address, MODEL.controller_address, request[0], request[1:]) for request in inquiries)


def library_version() -> str:
    try:
        return version("pvm-serial")
    except PackageNotFoundError:
        return "unknown"


def transport(port: str) -> SerialTransport:
    return SerialTransport(port, REPLY_SECONDS, SERIAL)


def probe(connection: Transport, address: int, inquiries: tuple[bytes, ...] = INQUIRIES) -> list[dict[str, object]]:
    """Send each inquiry once and return every byte that came back, valid or not."""
    records = []
    for packet in packets(address, inquiries):
        connection.flush()
        connection.write(packet)
        started = monotonic()
        received = b""
        reader = FrameReader()
        complete = False
        while not complete and (remaining := started + REPLY_SECONDS - monotonic()) > 0:
            chunk = connection.read(1, remaining)
            received += chunk
            reader.feed(chunk)
            try:
                complete = reader.pop() is not None
            except ProtocolError:
                pass
        records.append({
            "command": packet[4:-1].hex(" ").upper(), "tx": packet.hex(" ").upper(),
            "rx": received.hex(" ").upper(), "valid": complete,
            "elapsed_ms": round((monotonic() - started) * 1000, 1),
        })
        sleep(PAUSE_SECONDS)
    return records
