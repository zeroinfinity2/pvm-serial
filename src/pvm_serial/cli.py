"""Command-line interface. Its subcommands follow what the chosen model declares."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from pprint import pprint

from . import guide_terminal, probe
from .common import by_name, enum_name
from .exceptions import ModelLoadError, PVMError
from .guide import Guide
from .monitor import Monitor
from .registry import known_models, model
from .types import SwitchStatus

PROGRAM = "pvm-serial"
NEEDS_MODEL = ("status", "capabilities", "input", "tally", "scan", "picture", "rgb", "diagnostic")


def _serialize(value):
    if is_dataclass(value):
        data = {field.name: _serialize(getattr(value, field.name)) for field in fields(value)}
        if isinstance(value, SwitchStatus):
            data.update(tally=value.tally, overscan=value.overscan, underscan=value.underscan,
                        scan_mode=_serialize(value.scan_mode))
        return data
    if isinstance(value, dict):
        return {_serialize(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, Enum):
        return enum_name(value)
    if isinstance(value, bytes):
        return value.hex(" ").upper()
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [_serialize(item) for item in value]
    return value


def _hex_byte(text: str) -> int:
    value = int(text, 16)
    if len(text) != 2:
        raise ValueError("two hexadecimal digits")
    return value


def _add_model_commands(sub, kind: type[Monitor]) -> None:
    declared = kind.model
    groups = {}

    def add(path: str, write: str | None, help: str, run: Callable, *arguments: tuple[str, dict]) -> None:
        """Add one subcommand. `write` names the write it makes, whose label joins the help."""
        *parents, name = path.split()
        parent = sub
        for group in parents:
            if group not in groups:
                group_help = f"Commands for {group.replace('-', ' ')}"
                groups[group] = sub.add_parser(group, help=group_help).add_subparsers(dest=group, required=True)
            parent = groups[group]
        if write is not None:
            entry = declared.writes[write]
            notes = [f"Evidence: {entry.evidence}"]
            if entry.warning:
                notes.append(entry.warning.rstrip("."))
            if entry.harmful:
                notes.append("Needs --safe-mode off")
            help = f"{help}. {'. '.join(notes)}."
        command = parent.add_parser(name, help=help, description=help)
        for argument, options in arguments:
            command.add_argument(argument, **options)
        command.set_defaults(run=run)

    add("status", None, "Read the remote, input and switch status", lambda monitor, args: monitor.get_status())
    sub.add_parser("capabilities", help="Show what the driver offers for this model")
    if declared.inputs is not None:
        inputs = by_name(declared.inputs)
        add("input", "input", "Read or select the input",
            lambda monitor, args: (monitor.get_input() if args.input == "get"
                                   else monitor.set_input(inputs[args.input])),
            ("input", {"choices": ("get", *inputs)}))
    if "tally" in declared.writes:
        add("tally", "tally", "Switch the tally lamp",
            lambda monitor, args: monitor.set_tally(args.tally == "on"), ("tally", {"choices": ("on", "off")}))
    if declared.scan_modes:
        modes = by_name(declared.scan_modes)
        add("scan", "scan", "Read or set the scan mode",
            lambda monitor, args: (monitor.set_scan_mode(modes[args.scan]) if args.scan != "get"
                                   else monitor.get_switches() if "switches" in declared.reads
                                   else monitor.get_scan_mode()),
            ("scan", {"choices": ("get", *modes)}))
    if declared.picture:
        controls = by_name(declared.picture)
        add("picture get", None, "Read the picture settings",
            lambda monitor, args: monitor.get_picture_settings())
        add("picture set", "picture", "Set one picture control",
            lambda monitor, args: monitor.set_picture(controls[args.control], args.target),
            ("control", {"choices": controls}), ("target", {"type": int}))
    if "rgb" in declared.reads:
        add("rgb get", None, "Read the RGB configuration",
            lambda monitor, args: monitor.get_rgb_configuration())
        add("rgb set", "rgb", "Write the whole RGB byte, for RGB A and RGB B",
            lambda monitor, args: monitor.set_rgb_configuration(args.byte),
            ("byte", {"type": _hex_byte, "help": "Two hexadecimal digits, such as 69"}))
    if declared.diagnostics is not None:
        inquiries = by_name(declared.diagnostics)
        add("diagnostic", None, "Send an experimental, read-only inquiry",
            lambda monitor, args: monitor.inquire(inquiries[args.inquiry].value),
            ("inquiry", {"choices": inquiries}))
    kind.add_commands(add)


def _parser(kind: type[Monitor] | None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM, allow_abbrev=False,
        description="Control Sony PVM monitors over RS-232" if kind is None
        else f"Control a Sony {kind.model.name} over RS-232. {kind.model.status}.",
        epilog=None if kind else "Give --model to see that model's commands.",
    )
    parser.add_argument("--model", help="The monitor's model, for example PVM-1953MD")
    parser.add_argument("--port", help="Serial device, for example COM3 or /dev/ttyUSB0")
    parser.add_argument("--timeout", type=float, default=1.0, help="Reply timeout in seconds")
    parser.add_argument("--write-timeout", type=float, default=1.0, help="Write timeout in seconds")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    parser.add_argument("--verbose", action="store_true", help="Log hexadecimal packets to stderr")
    parser.add_argument("--allow-unverified", action="append", default=[], metavar="NAME",
                        help="Allow one write that nobody has verified on this model, by name. Repeatable")
    parser.add_argument("--safe-mode", choices=("on", "off"), default="on",
                        help="Off allows writes that could do harm, for this command only")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("models", help="List the known models and how far each was tested")
    sub.add_parser("guide", help="Test a monitor step by step, and get a report to share",
                   description="Test a listed monitor or add a new one, step by step. It asks for everything it "
                               "needs, shows each change before it is sent, and puts the old setting back.")
    ask = sub.add_parser("probe", help="Record an untested monitor's replies to known inquiries",
                         description=probe.__doc__)
    ask.add_argument("name", help="The model name on the monitor")
    ask.add_argument("file", type=Path, help="The new JSON file to write")
    ask.add_argument("--address", type=_hex_byte, default=probe.MODEL.monitor_address,
                     help="The monitor's address, 01 by default. Sony gives 02 for the PVM-20M7MDE")
    if kind is not None:
        _add_model_commands(sub, kind)
    else:
        for command in NEEDS_MODEL:
            sub.add_parser(command, add_help=False).add_argument("rest", nargs=argparse.REMAINDER)
    return parser


def _models(args) -> tuple[list[dict], int]:
    rows, failed = [], 0
    for known in known_models():
        row = {"model": known.name, "status": known.status, "package": known.package}
        try:
            row["status"] = known.load().model.status
        except ModelLoadError as exc:
            row["status"] = "Not available"
            row["error"] = str(exc)
            failed = 1
        rows.append(row)
    if not args.json:
        for row in rows:
            print(f"{row['model']:<14} {row['status']:<42} {row['package']}")
    for row in rows:
        if "error" in row:
            print(f"{PROGRAM}: {row['error']}", file=sys.stderr)
    return rows, failed


def _probe(args) -> int:
    print(f"This sends {len(probe.INQUIRIES)} inquiries to {args.port} at 9600 baud, 8E1, for {args.name}. "
          "A PVM-1953MD answered each of them. Nobody can promise that another model ignores what it doesn't know.")
    for packet in probe.packets(args.address):
        print("  " + packet.hex(" ").upper())
    try:
        answer = input("Send them? Type yes: ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        print("Nothing was sent.")
        return 1
    connection = probe.transport(args.port)
    with args.file.open("x", encoding="utf-8") as output:
        try:
            connection.open()
            records = probe.probe(connection, args.address)
        except PVMError:
            output.close()
            args.file.unlink()
            raise
        finally:
            connection.close()
        json.dump({"model": args.name, "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "pvm_serial": probe.library_version(), "address": f"{args.address:02X}",
                   "events": records}, output, indent=2)
        output.write("\n")
    print(f"{sum(record['valid'] for record in records)} of {len(records)} inquiries got a valid reply. "
          f"The replies are in {args.file}. The port isn't recorded.")
    return 0


def main(argv: list[str] | None = None) -> int:
    first = argparse.ArgumentParser(prog=PROGRAM, add_help=False, allow_abbrev=False)
    first.add_argument("--model")
    first.add_argument("--json", action="store_true")
    chosen, _ = first.parse_known_args(argv)
    json_errors = chosen.json
    try:
        kind = None if chosen.model is None else model(chosen.model)
        parser = _parser(kind)
        args = parser.parse_args(argv)
        if args.verbose:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter(
                "%(levelname)s %(message)s %(packet_hex)s", defaults={"packet_hex": ""},
            ))
            logging.basicConfig(level=logging.DEBUG, handlers=[handler])
        if args.command == "models":
            rows, status = _models(args)
            if args.json:
                print(json.dumps(rows))
            return status
        if args.command == "guide":
            if args.json or args.allow_unverified or args.safe_mode == "off":
                parser.error("guide asks for each change itself, and never turns safe mode off. "
                             "Use it without --json, --allow-unverified and --safe-mode")
            return guide_terminal.run(
                Guide(args.model, args.port, timeout=args.timeout, write_timeout=args.write_timeout))
        if kind is None and args.command != "probe":
            parser.error(f"--model is required for {args.command}. See {PROGRAM} models")
        if args.command == "capabilities":
            result = kind.capabilities
        else:
            if args.port is None:
                parser.error("--port is required for monitor operations")
            if args.command == "probe":
                return _probe(args)
            with kind(args.port, timeout=args.timeout, write_timeout=args.write_timeout,
                      allow_unverified=args.allow_unverified, safe_mode=args.safe_mode == "on") as monitor:
                result = args.run(monitor, args)
    except (PVMError, ValueError, OSError) as exc:
        error = {"type": type(exc).__name__, "message": str(exc)}
        if isinstance(exc, PVMError) and hasattr(exc, "observed"):
            error["observed"] = _serialize(exc.observed)
        print(json.dumps({"error": error}) if json_errors else f"{PROGRAM}: {exc}", file=sys.stderr)
        return 1
    output = _serialize(result)
    if args.json:
        print(json.dumps(output))
    else:
        pprint(output, sort_dicts=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
