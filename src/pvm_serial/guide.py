"""The guided test of a real monitor: its steps, the gate to the port, and the report.

Guide.steps() is a generator. It yields a Step, and expects the person's answer in return. It
holds no screen text, which is in guide_terminal.py, so another front end can use the same steps.
"""

from __future__ import annotations

import getpass
import json
import platform
import re
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from time import monotonic
from typing import Any

from . import probe
from .common import RGB_BYTES, enum_name, rgb_configuration
from .declaration import Evidence, Model, assumed_from
from .exceptions import (
    ModelLoadError, NegativeAcknowledgement, ProtocolError, ResponseTimeout, TransportError,
    UncertainWriteError, UnexpectedResponse, UnknownModel, VerificationError,
)
from .models import BUILT_IN
from .monitor import Monitor, relative_steps
from .protocol import ACK, Frame, FrameReader, build_frame
from .registry import _key, known_models, model as find_model
from .transport import SerialTransport, Transport
from .types import InputStatus, PictureControl, PictureLimits, RGBConfiguration, ScanMode

REMOTE = b"\x6e"
READS = ("remote", "input", "switches", "scan", "rgb", "picture")
CONTROLS = ("input", "scan", "tally", "rgb", "picture")
VOLUME_CAP = 10  # The guide never sends a higher volume, and leaves a louder monitor's volume alone.
VOLUME_STEP = 5
MODEL_NAME = re.compile(r"[A-Z]{2,4}-[A-Z0-9]{3,12}")
FORM = "https://github.com/zeroinfinity2/pvm-serial/issues/new?template=new-model.yml"


@dataclass(frozen=True, slots=True)
class Step:
    """One thing to show, and the answer it needs.

    asks: "" for none, "yes" for a typed yes, "choose" for one of `choices`, "pick" for a
    tuple of them, and "text" for the person's own words.
    """

    kind: str
    asks: str = ""
    choices: tuple[str, ...] = ()
    data: dict[str, Any] = field(default_factory=dict)


Steps = Iterator[Step]


class GateClosed(TransportError):
    """The gate let nothing through."""


class Gate:
    """The only way to the port. It passes declared inquiries, and packets that someone approved.

    Each approved packet passes once, in order. From the first one on, an exchange without the
    right reply closes the gate, so the library can't send its usual inquiry after it.
    """

    def __init__(self, inner: Transport, model: Model, inquiries: Collection[bytes], records: list[dict],
                 started: float) -> None:
        self._inner, self._model, self._inquiries = inner, model, frozenset(inquiries)
        self._records, self._started = records, started
        self._approved: list[bytes] = []
        self._strict = self._closed = False
        self._answered = True
        self._expected = 0
        self._reader = FrameReader()
        self.sent = 0  # Approved packets that passed since the last approve().

    def open(self) -> None:
        self._inner.open()

    def close(self) -> None:
        self._closed = True
        self._inner.close()

    def flush(self) -> None:
        self._inner.flush()

    def approve(self, packets: tuple[bytes, ...]) -> None:
        self._approved = list(packets)
        self.sent = 0

    def write(self, raw: bytes) -> None:
        change = raw in self._approved[:1]
        if self._closed or not (change or raw in self._inquiries) or (self._strict and not self._answered):
            self._closed = True
            raise GateClosed("Nothing more is sent")
        if change:
            del self._approved[0]
            self.sent += 1
            self._strict = True
        self._expected = ACK if change else raw[4] + self._model.reply_offset
        self._answered = False
        self._reader = FrameReader()
        self._records.append({"ms": round((monotonic() - self._started) * 1000), "tx": raw, "rx": b""})
        self._inner.write(raw)

    def read(self, size: int, timeout: float) -> bytes:
        chunk = self._inner.read(size, timeout)
        if chunk and self._records:
            self._records[-1]["rx"] += chunk
            self._reader.feed(chunk)
            for frame in _frames(self._reader):
                self._answered |= _is_reply(frame, self._model) and frame.command == self._expected
        return chunk


def _frames(reader: FrameReader) -> Iterator[Frame]:
    while True:
        try:
            frame = reader.pop()
        except ProtocolError:
            continue
        if frame is None:
            return
        yield frame


def _is_reply(frame: Frame, model: Model) -> bool:
    return (frame.destination, frame.source) == (model.controller_address, model.monitor_address)


def packet(model: Model, request: bytes) -> bytes:
    return build_frame(model.monitor_address, model.controller_address, request[0], request[1:])


def say(control: str, value: object) -> str:
    """A setting's value in words, for the screen and the report."""
    if isinstance(value, InputStatus):
        return f"code {value.code:02X}" if value.selected is None else say(control, value.selected)
    if control == "rgb" and type(value) is int:
        value = rgb_configuration(value)
    if isinstance(value, RGBConfiguration):
        sides = (f"{side}: {getattr(channel.signal, 'name', 'unknown')}, "
                 f"{getattr(channel.sync, 'name', 'unknown').lower()} sync"
                 for side, channel in (("A", value.a), ("B", value.b)))
        return f"{value.raw:02X} ({'; '.join(sides)})".replace("COMPONENT", "component")
    if value is None:
        return "unknown"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, ScanMode):
        return value.value
    return value.name.replace("_", " ") if isinstance(value, Enum) else str(value)


@dataclass(frozen=True, slots=True)
class Test:
    """One change and the way back, with the packets that the library will send for each."""

    control: str
    item: str  # What tells it from the control's other tests.
    method: str
    head: tuple
    old: Any
    new: Any
    change: tuple[bytes, ...]
    back: tuple[bytes, ...]
    evidence: Evidence
    source: str
    warning: str
    command: tuple[str, ...]  # The command line's words that put the old setting back.

    @property
    def title(self) -> str:
        return self.item if self.control == "picture" else self.control

    def words(self, value: object) -> str:
        return say(self.control, value)


def _picture_target(current: int, limits: PictureLimits) -> int:
    """A fifth of the range away, which a person can see, and towards its middle."""
    step = max(1, (limits.maximum - limits.minimum) // 5)
    return current - step if current > (limits.minimum + limits.maximum) // 2 else current + step


def _volume_target(current: int, limits: PictureLimits) -> int | None:
    """A little louder, or a little quieter at the cap. None if the volume, old or new, would be above the cap."""
    cap = min(VOLUME_CAP, (limits.maximum - limits.minimum) // 10)  # A short scale is loud sooner.
    step = min(VOLUME_STEP, cap)
    level = current - limits.minimum
    if not step or level > cap:
        return None
    return current + step if level + step <= cap else max(limits.minimum, current - step)


def _unclear(kind: type[Monitor], item: PictureControl) -> bool:
    """Whether the source leaves open which value in the reply is this control's, so its old value isn't known."""
    for base in kind.__mro__:  # An unlisted model has its family's doubts, and its declaration doesn't show them.
        model = vars(base).get("model")
        if model is not None and "picture" in model.reads and "picture" in model.writes:
            write = model.writes["picture"]
            if (model.reads["picture"].evidence is Evidence.UNKNOWN and write.evidence is not Evidence.UNKNOWN
                    and write.evidence_for(item) is Evidence.UNKNOWN):
                return True
    return False


def _rgb_target(raw: int, tried: frozenset | None) -> int:
    """Another signal type for RGB A. If only another sync was tried on this model, that one."""
    signal, sync = raw ^ 0x0C, raw ^ 0x03
    return sync if tried is not None and signal not in tried and sync in tried else signal


def plan(kind: type[Monitor], settings: dict[str, Any]) -> tuple[list[Test], list[tuple[str, str]]]:
    """The tests that start from these settings, and what is left out, with the reason."""
    model = kind.model
    tests: list[Test] = []
    skipped: list[tuple[str, str]] = []

    def add(control: str, item: str, method: str, head: tuple, old: object, new: object,
            requests: Callable[[Any, Any], list[bytes]], evidence_key: Callable[[Any], object],
            *words: str) -> None:
        write = model.writes[control]
        command = ("--allow-unverified", control) if write.evidence_for(evidence_key(old)) is not (
            Evidence.VERIFIED) else ()
        tests.append(Test(
            control, item, method, head, old, new,
            tuple(packet(model, request) for request in requests(old, new)),
            tuple(packet(model, request) for request in requests(new, old)),
            write.evidence_for(evidence_key(new)), write.source, write.warning, (*command, *words),
        ))

    for control in CONTROLS:
        write = model.writes.get(control)
        if write is None or write.harmful:
            continue
        encode = write.encode
        if control != "tally" and control not in settings:
            skipped.append((control, "unread"))
            continue
        old = settings.get(control)
        if control == "input":
            if old is None:
                skipped.append((control, "unknown"))
                continue
            for new in model.inputs:
                if new is not old:
                    add(control, say(control, new), "set_input", (), old, new,
                        lambda start, end: [encode(end)], lambda value: value, "input", enum_name(old))
        elif control == "scan":
            if old is None or old not in model.scan_modes:
                skipped.append((control, "unknown"))
                continue
            # shortcut: knows the library's two scan sequences, extend it if a model brings a third.
            if kind.set_scan_mode is Monitor.set_scan_mode:
                def requests(start: ScanMode, end: ScanMode) -> list[bytes]:
                    under = end is ScanMode.UNDERSCAN
                    return [encode(ScanMode.OVERSCAN if under else ScanMode.UNDERSCAN, False),
                            encode(ScanMode.UNDERSCAN if under else ScanMode.OVERSCAN, end is not ScanMode.NORMAL)]
            else:
                def requests(start: ScanMode, end: ScanMode) -> list[bytes]:
                    return [encode(end)]
            for new in model.scan_modes:
                if new is not old:
                    add(control, say(control, new), "set_scan_mode", (), old, new, requests,
                        lambda value: value, "scan", old.value)
        elif control == "tally":  # Without a readback, the old state comes from the person later.
            add(control, "", "set_tally", (), bool(old), not old, lambda start, end: [encode(end)],
                lambda value: value, "tally", say(control, bool(old)))
        elif control == "rgb":
            if old not in RGB_BYTES:
                skipped.append((control, "unknown"))
                continue
            add(control, "", "set_rgb_configuration", (), old, _rgb_target(old, write.values),
                lambda start, end: [encode(end)], lambda value: value, "rgb", "set", f"{old:02X}")
        else:
            # What nobody is sure of may stop the run, so those controls come last.
            for item in sorted(model.picture, key=lambda item: write.evidence_for(item) is Evidence.UNKNOWN):
                limits, steps = model.picture[item], old[item].steps
                if steps is None or not limits.minimum <= steps <= limits.maximum:
                    skipped.append((item.value, "unread" if steps is None else "outside"))
                    continue
                if _unclear(kind, item):
                    skipped.append((item.value, "unclear"))
                    continue
                target = (_volume_target if item is PictureControl.VOLUME else _picture_target)(steps, limits)
                if target is None:
                    skipped.append((item.value, "loud"))
                    continue

                def requests(start: int, end: int, item=item, limits=limits) -> list[bytes]:
                    # The same steps as set_picture(). If they ever differ, the gate refuses them.
                    values = (end,) if limits.max_step is None else relative_steps(model, item, start, end)
                    return [encode(item, value) for value in values]

                add(control, item.value, "set_picture", (item,), steps, target,
                    requests, lambda value, item=item: item, "picture", "set", item.value, str(steps))
    return tests, skipped


def fits(read: Any, model: Model, received: bytes) -> bool:
    """Whether one inquiry's reply has the shape that this model declares."""
    reader = FrameReader()
    reader.feed(received)
    return any(
        _is_reply(frame, model) and frame.command == read.request[0] + model.reply_offset
        and (read.length is None or len(frame.data) == read.length) and frame.data.startswith(read.prefix)
        for frame in _frames(reader))


def families() -> tuple[type[Monitor], ...]:
    """The built-in models with a source of their own. The others are copies of one of these."""
    return tuple(kind for kind in dict.fromkeys(BUILT_IN.values())
                 if any(read.evidence is not Evidence.UNKNOWN for read in kind.model.reads.values()))


def serial_ports() -> list[tuple[str, str]]:
    """The computer's ports and their descriptions. This opens none of them."""
    from serial.tools.list_ports import comports

    return [(found.device, found.description or "") for found in sorted(comports())]


class _End(Exception):
    def __init__(self, save: bool) -> None:
        self.save = save


class _Stop(Exception):
    """The person saw something unexpected."""


class Guide:
    """One guided run. See steps()."""

    def __init__(self, name: str | None = None, port: str | None = None, *, timeout: float = 1.0,
                 write_timeout: float = 1.0, ports: Callable[[], list[tuple[str, str]]] = serial_ports,
                 connect: Callable[..., Transport] = SerialTransport) -> None:
        self.kind, self.port = None, port
        self._timeouts = timeout, write_timeout
        self._ports, self._connect_to = ports, connect
        self._gate: Gate | None = None
        self._monitor: Monitor | None = None
        self._started = monotonic()
        self._private = {port} if port else set()
        self._new_name: str | None = None  # Of a model that isn't listed.
        self._family: type[Monitor] | None = None
        self._agreed: object = None
        self._skip_remote = False
        self._sound_down: bool | None = None  # None until the person was asked.
        self._settings: dict[str, Any] = {}
        self._pending: Test | None = None
        self._touched = False
        self._total = 0
        self._drafts: list[dict] = []
        self._records: list[dict] = []
        now = datetime.now(timezone.utc)
        self._stamp = now.strftime("%Y%m%d-%H%M%S")
        self.report: dict[str, Any] = {
            "report": 1, "model": None, "commands_of": None, "started": now.isoformat(timespec="seconds"),
            "versions": {"pvm-serial": probe.library_version(), "python": platform.python_version(),
                         "system": {"Darwin": "macOS"}.get(platform.system(), platform.system())},
            "remote_menu": None, "remote_code": None, "setup": {}, "ended": None, "settings_before": {},
            "settings_match": None, "problems": [], "comparison": [], "tests": [], "skipped": [], "not_tested": [],
            "put_back_by_hand": None, "packets": [],
        }
        if name is not None:
            self._list(name)

    # The run

    def steps(self) -> Steps:
        """Yield each step. Send its answer back, or throw KeyboardInterrupt to stop."""
        save, stop = True, None
        try:
            yield from self._run()
            self.report["ended"] = "finished"
        except _End as end:
            save = end.save
            self.report["ended"] = "without tests"
        except KeyboardInterrupt:
            stop = {"reason": "interrupted"}
        except Exception as exc:  # Whatever fails, the person must learn what to put back.
            stop = self._explain(exc)
        finally:
            self._disconnect()
        if stop is not None:
            self.report["ended"] = f"stopped: {stop['reason']}"
            pending = self.changed
            if pending is not None:
                self.report["put_back_by_hand"] = f"{pending.title}: {pending.words(pending.old)}"
            yield Step("stopped", data={
                **stop, "test": pending, "port": self.port, "total": self._total,
                "listed": None if self._new_name or self.kind is None else self._name(),
                "done": sum(test["result"] == "finished" for test in self.report["tests"])})
        if save and self._records:
            yield from self._save()

    def _run(self) -> Steps:
        yield Step("start", data={"version": self.report["versions"]["pvm-serial"]})
        if self.kind is None:
            goal = yield Step("goal", "choose", ("listed", "unlisted", "quit"))
            if goal == "quit":
                raise _End(False)
            if goal == "listed":
                yield from self._choose_model()
            if self.kind is None:
                yield from self._identify()
        yield from self._contact()
        yield from self._test()

    @property
    def changed(self) -> Test | None:
        """The test whose old setting may not be back yet."""
        return self._pending if self._touched else None

    def _name(self) -> str:
        return self._new_name or self.report["model"]

    def _explain(self, exc: Exception) -> dict[str, Any]:
        """Why the run stopped. Messages of errors stay out, because they can name the port."""
        if isinstance(exc, _Stop):
            return {"reason": "person"}
        if isinstance(exc, VerificationError):
            control = self._pending.control if self._pending else ""
            return {"reason": "mismatch", "reported": say(control, exc.observed.value),
                    "expected": say(control, exc.expected)}
        if isinstance(exc, NegativeAcknowledgement):
            return {"reason": "refused", "code": exc.code}
        if isinstance(exc, UncertainWriteError):
            exc = exc.write_error or exc.__cause__ or exc
        for kind, reason in ((GateClosed, "changed"), (TransportError, "lost"), (ResponseTimeout, "no-answer"),
                             (NegativeAcknowledgement, "unchecked"), (ProtocolError, "wrong-reply")):
            if isinstance(exc, kind):
                return {"reason": reason}
        return {"reason": "internal", "error": type(exc).__name__}

    # The connection

    def _connect(self, model: Model, inquiries: Collection[bytes]) -> Gate:
        self._gate = Gate(self._connect_to(self.port, self._timeouts[1], model.serial), model,
                          inquiries, self._records, self._started)
        return self._gate

    def _disconnect(self) -> None:
        gate, self._gate, self._monitor = self._gate, None, None
        if gate is not None:
            try:
                gate.close()
            except TransportError:
                pass  # The port is gone, and nothing more is sent either way.

    def _list(self, name: str) -> None:
        """Use a listed model, under the exact name that it has in the list."""
        self.kind = find_model(name)
        self.report["model"] = next(found for found in self.kind.model.names if _key(found) == _key(name))

    def _choose_model(self) -> Steps:
        self.kind = None
        known = known_models()
        while self.kind is None:
            name = yield Step("model", "choose", (*(item.name for item in known), "unlisted"),
                              {"known": [(item.name, item.status or f"From the package {item.package}")
                                         for item in known]})
            if name == "unlisted":
                return
            try:
                self._list(name)
            except ModelLoadError:
                yield Step("model-failed", data={"name": name})

    def _choose_port(self) -> Steps:
        while self.port is None:
            found = self._ports()
            answer = yield Step("port", "choose", (*(name for name, _ in found), "again", "type", "quit"),
                                {"ports": found})
            if answer == "quit":
                raise _End(False)
            if answer == "type":
                answer = (yield Step("port-name", "text")).strip() or "again"
            if answer != "again":
                self.port = answer
                self._private.add(answer)

    def _ask_menu(self) -> Steps:
        while self.report["remote_menu"] is None:
            answer = yield Step("menu", "choose", ("both", "remote", "local", "unknown"))
            if answer == "local":
                yield Step("menu-local")
            else:
                self.report["remote_menu"] = answer

    def _after_problem(self, kind: str, choices: tuple[str, ...], **data: Any) -> Steps:
        """Show what went wrong before any change, and do what most choices need. Returns the choice."""
        self._disconnect()
        self.report["problems"].append({
            "model": self.report["model"], "problem": kind, "inquiry": data.get("name") or None,
            "address": f"{data['address']:02X}" if "address" in data else None})
        answer = yield Step(kind, "choose", (*choices, "report", "quit"), data)
        if answer in ("report", "quit"):
            raise _End(answer == "report")
        if answer in ("port", "model"):
            self.port = self.report["remote_menu"] = None
        elif kind == "local":
            self.report["remote_menu"] = None
        return answer

    def _contact(self) -> Steps:
        """Connect to a declared model and read its settings, until that works or the person quits."""
        while True:
            yield from self._choose_port()
            yield from self._ask_menu()
            problem = yield from self._first_questions()
            if problem is None:
                return
            kind, choices, data = problem
            if self._new_name:
                choices = tuple(choice for choice in choices if choice != "model")
            answer = yield from self._after_problem(kind, choices, model=self._name(), **data)
            self._skip_remote = answer == "skip-remote"
            if answer == "model":
                self.report["model"] = None
                yield from self._choose_model()
                if self.kind is None:
                    yield from self._identify()

    def _first_questions(self) -> Steps:
        model = self.kind.model
        self.report["model"] = self._name()
        self.report["commands_of"] = (self._family or self.kind).model.name
        names = [name for name in READS if name in model.reads and not (name == "remote" and self._skip_remote)]
        packets = [(name, packet(model, model.reads[name].request)) for name in names]
        if self._agreed is not self.kind:
            if (yield Step("inquiries", "yes", data={"model": self._name(), "packets": packets})) != "yes":
                yield Step("nothing-sent", data={"earlier": bool(self._records)})
                raise _End(bool(self._records))
            self._agreed = self.kind
        self._monitor = self.kind(transport=self._connect(model, {raw for _, raw in packets}),
                                  timeout=self._timeouts[0])
        self._settings, remote, name = {}, None, ""
        retry = ("retry", "port", "model")
        try:
            self._monitor.open()
        except TransportError:
            return "port-failed", ("retry", "port"), {"lost": False}
        try:
            for name in names:
                value = self._monitor._read(name).value
                if name != "remote":
                    self._settings.update(_controls(name, value))
                    continue
                remote = value
                self.report["remote_code"] = f"{value.code:02X}"
                unknown = value.mode is None
                if getattr(value.mode, "name", "") == "LOCAL" or (
                        unknown and self.report["remote_menu"] not in ("both", "remote")):
                    return "local", ("retry",), {"code": value.code, "unknown": unknown}
        except TransportError:
            return "port-failed", ("retry", "port"), {"lost": True}
        except NegativeAcknowledgement as exc:
            return "inquiry-refused", retry, {"name": name, "code": exc.code}
        except UnexpectedResponse as exc:
            read = model.reads[name]
            return "no-fit", ("model",), {"name": name, "sent": packet(model, read.request), "received": exc.raw,
                                          "length": read.length}
        except (ResponseTimeout, ProtocolError) as exc:
            unclear = name == "remote" and model.reads["remote"].evidence is Evidence.UNKNOWN and (
                "input" in model.reads and model.reads["input"].evidence is not Evidence.UNKNOWN)
            return "no-reply", (*retry, *(("skip-remote",) if unclear else ())), {
                "name": name, "garbled": isinstance(exc, ProtocolError), "address": model.monitor_address}
        shown = []
        for control in CONTROLS:
            if control == "picture" and control in self._settings:
                shown += [(item.value, say(control, self._settings[control][item].steps)) for item in model.picture]
            elif control in self._settings:
                shown.append((control, say(control, self._settings[control])))
        self.report["settings_before"] = dict(shown)
        answer = yield Step("settings", "choose", ("yes", "no", "unsure"), {
            "remote": remote, "settings": shown, "menu": self.report["remote_menu"],
            "picture": "picture" in self._settings})
        self.report["settings_match"] = answer
        if answer == "no":
            self.report["setup"]["difference"] = self._clean((yield Step("difference", "text")))
            if (yield Step("go-on", "choose", ("go", "report"))) == "report":
                raise _End(True)
        return None

    # A model that isn't listed

    def _identify(self) -> Steps:
        """Compare an unlisted monitor's replies with the known families, and choose one or end."""
        name, wrong = "", False
        while not MODEL_NAME.fullmatch(name):
            name = (yield Step("name", "text", data={"again": wrong})).strip().upper().removeprefix("SONY ")
            wrong = True
        try:
            self._list(name)
        except UnknownModel:
            self._new_name = self.report["model"] = name
        else:
            yield Step("already-listed", data={"name": name})
            return
        known = families()
        addresses = list(dict.fromkeys(kind.model.monitor_address for kind in known))
        position = 0
        while True:
            yield from self._choose_port()
            yield from self._ask_menu()
            address = addresses[position]
            group = [kind for kind in known if kind.model.monitor_address == address]
            # The remote status comes first, as in the probe.
            inquiries = tuple(sorted({request for kind in group for request in kind.model.inquiries},
                                     key=lambda request: (request != REMOTE, request)))
            packets = probe.packets(address, inquiries)
            names = [kind.model.name for kind in group]
            if self._agreed != address:
                if (yield Step("probe", "yes", data={"name": name, "packets": packets, "families": names})) != "yes":
                    yield Step("nothing-sent", data={"earlier": bool(self._records)})
                    raise _End(bool(self._records))
                self._agreed = address
            first = len(self._records)
            # shortcut: one address means one set of port settings, split the group if a model differs.
            gate = self._connect(group[0].model, packets)
            opened = False
            try:
                gate.open()
                opened = True
                probe.probe(gate, address, inquiries)
            except TransportError:
                yield from self._after_problem("port-failed", ("retry", "port"), lost=opened)
                continue
            replies = {record["tx"]: record["rx"] for record in self._records[first:]}
            if not any(replies.values()):
                more = ("address",) if position + 1 < len(addresses) else ()
                answer = yield from self._after_problem(
                    "no-reply", (*more, "retry", "port"), model=name, name="", garbled=False, address=address,
                    next=[kind.model.name for kind in known if kind.model.monitor_address == addresses[position + 1]]
                    if more else [], next_address=addresses[position + 1] if more else None)
                position = position + 1 if answer == "address" else 0
                continue
            code = _local(group, replies)
            if code is not None:
                yield from self._after_problem("local", ("retry",), code=code, unknown=False)
                continue
            break
        self._disconnect()
        self._agreed = None
        table = []
        for kind in group:
            misses = [key for key, read in kind.model.reads.items()
                      if not fits(read, kind.model, replies[packet(kind.model, read.request)])]
            table.append((kind, len(kind.model.reads) - len(misses), len(kind.model.reads), misses))
        table.sort(key=lambda row: row[1] / row[2], reverse=True)
        rows = [(kind.model.name, good, total, misses) for kind, good, total, misses in table]
        self.report["comparison"] = [
            {"family": family, "fit": good, "of": total, "other_shape": misses} for family, good, total, misses in rows]
        full = [kind for kind, _, _, misses in table if not misses]
        if len(full) != 1:
            answer = yield Step("no-match", "choose", ("report", "quit"), {"rows": rows, "several": len(full) > 1})
            raise _End(answer == "report")
        family = full[0]
        alike = sorted(name for name, kind in BUILT_IN.items() if issubclass(kind, family) and kind is not family)
        answer = yield Step("match", "choose", ("go", "report", "quit"), {
            "rows": rows, "family": family.model.name, "alike": alike})
        if answer != "go":
            raise _End(answer == "report")
        self._family = family
        self.kind = type(name.replace("-", ""), (family,), {
            "model": assumed_from(family.model, name, _reason(family))})

    # The tests

    def _test(self) -> Steps:
        model = self.kind.model
        self.report["not_tested"] = [
            [name, "safe mode guards it" if write.harmful else "not part of this tool"]
            for name, write in model.writes.items() if write.harmful or name not in CONTROLS]
        tests, skipped = plan(self.kind, self._settings)
        if self.report["settings_match"] == "no":  # Unlike an input, a picture value may be wrong without a sign.
            tests = [test for test in tests if test.control != "picture"]
            skipped = [item for item in skipped if item[0] in CONTROLS and item[0] != "picture"]
            if "picture" in model.writes:
                skipped.append(("picture", "mismatch"))
        self.report["skipped"] = [list(item) for item in skipped]
        if not tests:
            yield Step("no-tests", data={"skipped": skipped})
            return
        controls = tuple(dict.fromkeys(test.control for test in tests))
        chosen = yield Step("tests", "pick", controls, {"tests": tests, "skipped": skipped})
        self.report["skipped"] += [[control, "not chosen"] for control in controls if control not in chosen]
        tests = [test for test in tests if test.control in chosen]
        self._total = len(tests)
        for number, test in enumerate(tests, 1):
            yield from self._one(test, number)

    def _skip(self, test: Test, reason: str) -> None:
        self.report["skipped"].append([" ".join(filter(None, (test.control, test.item))), reason])

    def _one(self, planned: Test, number: int) -> Steps:
        """Change one setting, ask what the person saw, and put it back."""
        control = planned.control
        # On a model that nobody is sure of, another control's command could change the volume.
        if control == "picture" and (
                planned.item == PictureControl.VOLUME.value or planned.evidence is Evidence.UNKNOWN):
            if self._sound_down is None:
                self._sound_down = (yield Step("sound", "yes")) == "yes"
            if not self._sound_down:
                self._skip(planned, "the person didn't turn the sound down")
                return
        name = _read_of(self.kind.model, control)
        if name is not None:
            settings = _controls(name, self._monitor._read(name).value)  # Someone may have used the front panel.
        else:
            lit = yield Step("lamp", "choose", ("yes", "no", "unsure"), {
                "number": number, "total": self._total, "warning": planned.warning})
            if lit == "unsure":
                self._skip(planned, "the person couldn't see the old state")
                return
            settings = {control: lit == "yes"}
        test = next((found for found in plan(self.kind, settings)[0]
                     if (found.control, found.item) == (control, planned.item)), None)
        if test is None:
            self._skip(planned, "the setting was changed by hand")
            yield Step("moved", data={"test": planned})
            return
        if (yield Step("test", "yes", data={"test": test, "number": number, "total": self._total})) != "yes":
            self._skip(test, "the person skipped it")
            return
        result = {
            "control": control, "item": test.item, "evidence_before": str(test.evidence), "source": test.source,
            "old": test.words(test.old), "new": test.words(test.new), "change_packets": [], "monitor_reported": None,
            "person_saw": None, "back_packets": [], "monitor_reported_after": None, "person_saw_after": None,
            "note": "", "result": "stopped",
        }
        self.report["tests"].append(result)
        self._pending, self._touched = test, False
        result["monitor_reported"] = self._apply(test, test.change, test.new, result["change_packets"])
        seen = yield Step("seen", "choose", ("changed", "nothing", "unsure", "other"), {
            "test": test, "reported": result["monitor_reported"]})
        result["person_saw"] = seen
        if seen == "other":
            yield from self._unexpected(result)
        result["monitor_reported_after"] = self._apply(test, test.back, test.old, result["back_packets"])
        after = yield Step("restored", "choose", ("yes", "no", "unsure"), {
            "test": test, "reported": result["monitor_reported_after"]})
        result["person_saw_after"] = after
        if after == "no":
            yield from self._unexpected(result)
        result["result"] = "finished"
        self._pending, self._touched = None, False
        yield Step("recorded", data={"result": result})

    def _unexpected(self, result: dict) -> Steps:
        self._disconnect()  # First of all, so that nothing can follow.
        result["note"] = self._clean((yield Step("describe", "text")))
        raise _Stop

    def _apply(self, test: Test, packets: tuple[bytes, ...], value: object, used: list[int]) -> str:
        """Let the library make one approved change, and return what the monitor then reports."""
        first = len(self._records)
        self._gate.approve(packets)
        self._monitor.allow_unverified = frozenset((test.control,))
        try:
            change = getattr(self._monitor, test.method)(*test.head, value)
        finally:
            self._touched |= self._gate.sent > 0
            self._monitor.allow_unverified = frozenset()
            self._gate.approve(())
            used.extend(range(first, len(self._records)))
        self._drafts.append({"method": test.method, "arguments": (*test.head, value), "records": tuple(used)})
        return "no readback" if change.serially_reported is None else test.words(change.serially_reported.value)

    # The report

    def _clean(self, text: str) -> str:
        """The person's words on one line, without what identifies the computer."""
        return clean(text, self._private)

    def _save(self) -> Steps:
        for name in ("adapter", "cable", "picture", "notes"):
            self.report["setup"][name] = self._clean((yield Step(f"setup-{name}", "text")))
        self.report["packets"] = [
            {"ms": record["ms"], "tx": record["tx"].hex(" ").upper(), "rx": record["rx"].hex(" ").upper()}
            for record in self._records]
        drafts = {}
        if self._family is not None:
            drafts = draft_files(self._new_name, self._family, self.report, self._drafts, self._records)
        name = f"pvm-report-{self.report['model']}-{self._stamp}.txt"
        text = report_text(self.report, drafts)
        answer = yield Step("report", "choose", ("save", "quit"), {
            "text": text, "files": {name: text, **drafts}, "stopped": self.report["ended"].startswith("stopped")})
        if answer == "save":
            yield Step("saved", data={
                "name": name, "drafts": tuple(drafts), "tests": self.report["tests"], "model": self.report["model"],
                "unlisted": self._new_name is not None, "form": FORM})


def _controls(name: str, value: Any) -> dict[str, Any]:
    """The controls' settings in one read's value."""
    if name == "input":
        return {"input": value.selected}
    if name == "switches":
        return {"scan": value.scan_mode, "tally": value.tally}
    return {name: value.raw if name == "rgb" else value}


def _read_of(model: Model, control: str) -> str | None:
    """The read that reports a control, if there is one."""
    if control in ("scan", "tally") and "switches" in model.reads:
        return "switches"
    return control if control in model.reads else None


def _local(group: list[type[Monitor]], replies: dict[bytes, bytes]) -> int | None:
    """The remote status code, if the monitor says that it is in LOCAL."""
    for kind in group:
        read = kind.model.reads["remote"]
        received = replies[packet(kind.model, read.request)]
        if fits(read, kind.model, received):
            reader = FrameReader()
            reader.feed(received)
            for frame in _frames(reader):
                if len(frame.data) == read.length and getattr(read.decode(frame.data).mode, "name", "") == "LOCAL":
                    return frame.data[0]
    return None


def clean(text: str, private: Collection[str]) -> str:
    try:
        user = getpass.getuser()
    except (OSError, KeyError, ImportError):
        user = ""
    words = {*private, *(re.split(r"[\\/]", name)[-1] for name in private), str(Path.home()), platform.node(), user}
    for word in sorted(filter(None, words), key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", "[removed]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?i)(?<!\w)(/dev/\S+|COM\d+(?!\w)|/home/\S+|/Users/\S+|[A-Z]:\\\S+|\S+@\S+\.\w+)", "[removed]",
                  text)
    return " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())


def _reason(family: type[Monitor]) -> str:
    return f"Assumed from the {family.model.name} after a guided test. No maintainer has reviewed it."


MENU = {"both": "REMOTE & LOCAL", "remote": "REMOTE", "unknown": "not found", None: "not asked"}
SAW = {"changed": "the expected change", "nothing": "no change", "unsure": "couldn't tell",
       "other": "something else", None: "no answer"}
SAW_AFTER = {"yes": "as before", "no": "not as before", "unsure": "couldn't tell", None: "no answer"}
PROBLEMS = {
    "port-failed": "the port didn't open, or the connection was lost", "no-reply": "no reply, or a damaged one",
    "no-fit": "the reply doesn't fit this model", "inquiry-refused": "the monitor refused an inquiry",
    "local": "the monitor was in LOCAL, or in an unknown remote status",
}
WHY_SKIPPED = {
    "unknown": "its current setting has a code we don't know, so it couldn't be put back",
    "loud": f"it is louder than this tool ever sends, which is {VOLUME_CAP} at most, so it couldn't be put back",
    "mismatch": "the monitor's answer doesn't match what the person sees, so it couldn't be put back",
    "unclear": "Sony's manual is unclear about which value is this control's, so it couldn't be put back",
    "outside": "its current setting is outside the values that were tried, so it couldn't be put back",
    "unread": "its current setting can't be read",
}


def report_text(report: dict[str, Any], drafts: dict[str, str]) -> str:
    """The readable part, the drafts, and the same facts as JSON."""
    setup, packets = report["setup"], report["packets"]
    lines = [
        "PVM TEST REPORT",
        "One person's test. It verifies nothing by itself: a maintainer must review it.",
        "",
        f"Model on the label   {report['model']}",
        f"Commands used        {report['commands_of'] or 'inquiries only'}",
        f"Started              {report['started']}",
        "Versions             " + ", ".join(f"{name} {found}" for name, found in report["versions"].items()),
        f"REMOTE menu          {MENU[report['remote_menu']]}",
        f"REMOTE status        {report['remote_code'] or 'not read'}",
        f"Ended                {report['ended']}",
        *(f"{name.capitalize():<20} {text}" for name, text in setup.items() if text),
        "", "SETTINGS BEFORE",
        *(f"  {name:<12} {value}" for name, value in report["settings_before"].items()),
        f"  The person says they match the monitor: {report['settings_match'] or 'not asked'}",
    ]
    if report["problems"]:
        lines += ["", "PROBLEMS BEFORE THE TESTS", *(
            f"  {found['model']}: {PROBLEMS[found['problem']]}"
            + (f", inquiry {found['inquiry']}" if found["inquiry"] else "")
            + (f", address {found['address']}" if found["address"] else "") for found in report["problems"])]
    if report["comparison"]:
        lines += ["", "COMPARED WITH KNOWN MONITORS (the shape of the replies only)"]
        lines += [f"  {row['family']:<20} {row['fit']} of {row['of']}"
                  + (f"   other shape: {', '.join(row['other_shape'])}" if row["other_shape"] else "")
                  for row in report["comparison"]]

    def exchanges(numbers: list[int]) -> list[str]:
        return [line for number in numbers for line in (
            f"    sent       {packets[number]['tx']}", f"    received   {packets[number]['rx'] or 'nothing'}")]

    for number, test in enumerate(report["tests"], 1):
        lines += [
            "", f"TEST {number}: {test['control']} {test['item']}".rstrip() + f", {test['old']} to {test['new']}",
            f"  Evidence before        {test['evidence_before']} ({test['source']})", "  Change",
            *exchanges(test["change_packets"]),
            f"  Monitor reported       {test['monitor_reported'] or 'not confirmed'}",
            f"  Person saw             {SAW[test['person_saw']]}", "  Put back",
            *(exchanges(test["back_packets"]) or ["    not sent"]),
            f"  Monitor reported       {test['monitor_reported_after'] or 'not confirmed'}",
            f"  Person saw             {SAW_AFTER[test['person_saw_after']]}",
            *([f"  Note                   {test['note']}"] if test["note"] else []),
            f"  Result                 {test['result']}",
        ]
    if report["put_back_by_hand"]:
        lines += ["", f"NOT PUT BACK BY THE TOOL: {report['put_back_by_hand']}"]
    tried = [test for test in report["tests"] if test["result"] == "finished"]
    lines += ["", "VALUES TRIED, in finished tests. Nothing else is covered.",
              *(f"  {test['control']} {test['item'] if test['control'] == 'picture' else ''}".rstrip()
                + f": {test['new']}, then {test['old']}" for test in tried)]
    lines += ["", "NOT TESTED", *(f"  {name}: {WHY_SKIPPED.get(reason, reason)}"
                                  for name, reason in (*report["skipped"], *report["not_tested"]))]
    lines += ["", "ALL PACKETS, with milliseconds since the start",
              *(f"  {record['ms']:>8}  sent {record['tx']}   received {record['rx'] or 'nothing'}"
                for record in packets)]
    for name, text in drafts.items():
        lines += ["", f"DRAFT FILE {name}", text.rstrip()]
    return "\n".join((*lines, "", "DATA", json.dumps(report, indent=1), ""))


def _code(value: object) -> str:
    if isinstance(value, (ScanMode, PictureControl)):
        return f"{type(value).__name__}.{value.name}"
    return f"monitor.Input.{value.name}" if isinstance(value, Enum) else repr(value)


def draft_files(name: str, family: type[Monitor], report: dict[str, Any], calls: list[dict],
                records: list[dict]) -> dict[str, str]:
    """A model file and its tests, for a maintainer. Every operation stays unknown."""
    short, base = name.replace("-", ""), family.__name__
    module = name.lower().replace("-", "_")
    tried = "\n".join(f"# {test['control']} {test['item'] if test['control'] == 'picture' else ''}".rstrip()
                      + f": {test['new']}, then {test['old']}. The person saw {SAW[test['person_saw']]}."
                      for test in report["tests"] if test["result"] == "finished") or "# None."
    declaration = f'''"""Sony {name}. Assumed from a similar model, untested.

A draft from a guided test on {report['started'][:10]}. A maintainer must review it.
"""

from pvm_serial import assumed_from
from {family.__module__} import MODEL, {base}

REASON = "{_reason(family)}"

# Values tried in the guided test:
{tried}


class {short}({base}):
    """Sony {name}. Assumed from a similar model, untested."""

    model = assumed_from(MODEL, "{name}", REASON)
'''
    model = family.model
    replies = {}
    for key in READS:
        read = model.reads.get(key)
        for record in records if read else ():
            if record["tx"] == packet(model, read.request) and fits(read, model, record["rx"]):
                replies.setdefault(key, (record["tx"].hex(" ").upper(), record["rx"].hex(" ").upper()))
    reads = "\n".join(f'    ("{key}", "{sent}",\n     "{received}"),' for key, (sent, received) in replies.items())
    changes = "\n".join(
        f'    (lambda monitor: monitor.{call["method"]}({", ".join(map(_code, call["arguments"]))}), (\n'
        + "\n".join(f'        ("{records[number]["tx"].hex(" ").upper()}", '
                    f'"{records[number]["rx"].hex(" ").upper()}"),' for number in call["records"])
        + "\n    ))," for call in calls)
    tests = f'''"""Packets recorded from one {name} by a guided test. A draft for a maintainer.

They show what the monitor answered. They don't show what its picture did.
"""

import unittest

from pvm_serial import PictureControl, ScanMode
from pvm_serial.protocol import parse_frame

try:
    from pvm_serial.models.{module} import {short}
except ImportError:
    from {module} import {short}

READS = (
{reads}
)
CHANGES = (
{changes}
)


class Replay:
    """Expects the recorded packets in order, and gives the recorded replies."""

    def __init__(self, exchanges):
        self.exchanges = [tuple(map(bytes.fromhex, pair)) for pair in exchanges]
        self.rx = b""

    def open(self):
        pass

    def close(self):
        pass

    def write(self, raw):
        sent, self.rx = self.exchanges.pop(0)
        if raw != sent:
            raise AssertionError(f"Sent {{raw.hex(' ')}}, recorded {{sent.hex(' ')}}")

    def read(self, size, timeout):
        data, self.rx = self.rx[:size], self.rx[size:]
        return data


class {short}Tests(unittest.TestCase):
    def test_reads(self):
        for name, sent, received in READS:
            with self.subTest(name):
                read = {short}.model.reads[name]
                self.assertEqual(parse_frame(bytes.fromhex(sent)).raw[4:-1], read.request)
                with {short}(transport=Replay([(sent, received)])) as monitor:
                    monitor._read(name)

    def test_changes(self):
        for change, exchanges in CHANGES:
            replay = Replay(exchanges)
            with self.subTest(sent=exchanges[0][0]), {short}(
                    transport=replay, allow_unverified={short}.model.writes) as monitor:
                change(monitor)
                self.assertEqual(replay.exchanges, [])


if __name__ == "__main__":
    unittest.main()
'''
    return {f"{module}.py": declaration, f"test_{module}.py": tests}
