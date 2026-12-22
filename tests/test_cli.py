import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from example_model import PVMEXAMPLE
from pvm_serial import cli, probe, registry
from pvm_serial import monitor as driver
from test_driver import SimulatedMonitor
from test_models import Script
from test_registry import STATUS, entry, installed


def run(*arguments, transport=None, answer=None):
    """The exit status, the output and the errors of one command. No port is opened."""
    stdout, stderr = io.StringIO(), io.StringIO()

    def open_port(port, *settings):
        if transport is None:
            raise AssertionError("This command must not open a port")
        return transport

    def ask(prompt):
        if answer is None:
            raise EOFError
        return answer

    with patch.object(driver, "SerialTransport", open_port), patch.object(probe, "SerialTransport", open_port), (
        patch("builtins.input", ask)
    ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            status = cli.main(list(arguments))
        except SystemExit as exc:
            status = exc.code
    return status, stdout.getvalue(), stderr.getvalue()


class CliTests(unittest.TestCase):
    def test_models(self):
        with installed():
            status, output, _ = run("--json", "models")
            self.assertEqual((status, {row["model"]: row["status"] for row in json.loads(output)}), (0, STATUS))
            status, output, _ = run("models")
            self.assertEqual(status, 0)
            for name, label in STATUS.items():
                self.assertRegex(output, f"{name} +{label}")
        with installed(entry("PVM-EXAMPLE", PVMEXAMPLE), entry("PVM-BROKEN", ImportError("no module"))):
            status, output, errors = run("models")
        self.assertEqual(status, 1)
        self.assertRegex(output, "PVM-EXAMPLE +From Sony's manual, untested +other-package")
        self.assertRegex(output, "PVM-BROKEN +Not available +other-package")
        self.assertIn("PVM-BROKEN from the package other-package failed to load", errors)

    def test_a_model_is_required(self):
        for command in ("status", "capabilities", "tally on", "picture set brightness 0"):
            status, _, errors = run("--port", "virtual", *command.split())
            self.assertEqual(status, 2)
            self.assertIn("--model is required", errors)
        status, _, errors = run("--model", "PVM-0", "--json", "status")
        self.assertEqual((status, json.loads(errors)["error"]["type"]), (1, "UnknownModel"))

    def test_commands_follow_the_model(self):
        for model, present, absent in (
            ("PVM-1953MD", ("rgb", "diagnostic"), ("degauss", "reset", "landing")),
            ("PVM-20M7MDE", ("landing", "save", "reset"), ("diagnostic", "v-hold")),
            ("PVM-20M2MDU", ("v-hold", "sub-control", "preset-adjust"), ("landing",)),
        ):
            status, output, _ = run("--model", model, "--help")
            self.assertEqual(status, 0)
            self.assertIn(STATUS[model], " ".join(output.split()))
            for name in present:
                self.assertRegex(output, rf"\n    {name}\b")
            for name in absent:
                self.assertNotRegex(output, rf"\n    {name}\b")
        for command in ("save", "reset", "tally"):
            output = " ".join(run("--model", "PVM-20M7MDE", command, "--help")[1].split())
            self.assertIn(PVM20M7MDE_WARNINGS[command], output)
            self.assertEqual("--safe-mode off" in output, command != "tally")

    def test_refusals_and_opt_ins(self):
        base = ("--model", "PVM-20M7MDE", "--port", "virtual", "--json")
        kind = registry.model("PVM-20M7MDE")
        for options, error in (
            ((), "SafeModeError"), (("--allow-unverified", "reset"), "SafeModeError"),
            (("--safe-mode", "off"), "UnverifiedWrite"),
            (("--safe-mode", "off", "--allow-unverified", "save"), "UnverifiedWrite"),
        ):
            transport = Script(kind.model)
            status, _, errors = run(*base, *options, "reset", "landing", transport=transport)
            self.assertEqual((status, json.loads(errors)["error"]["type"]), (1, error))
            self.assertEqual(transport.requests, [])
        transport = Script(kind.model, b"\x04")
        status, output, _ = run(*base, "--safe-mode", "off", "--allow-unverified", "reset", "reset", "landing",
                                transport=transport)
        self.assertEqual((status, transport.requests), (0, [bytes.fromhex("4E 08 00 00")]))
        self.assertEqual(json.loads(output)["requested"], ["landing"])
        self.assertEqual(run(*base, "--allow-unverified", "everything", "status")[0], 1)

    def test_rgb_byte(self):
        base = ("--model", "PVM-1953MD", "--port", "virtual", "--json")
        monitor = SimulatedMonitor()
        status, output, _ = run(*base, "rgb", "set", "6A", transport=monitor)
        self.assertEqual((status, json.loads(output)["requested"], monitor.rgb), (0, 0x6A, 0x6A))
        status, _, errors = run(*base, "rgb", "set", "55", transport=monitor)
        self.assertEqual((status, json.loads(errors)["error"]["type"], monitor.rgb), (1, "UnverifiedWrite", 0x6A))
        self.assertEqual(run(*base, "--allow-unverified", "rgb", "rgb", "set", "55", transport=monitor)[0], 0)
        self.assertEqual(run(*base, "rgb", "set", "6")[0], 2)


PVM20M7MDE_WARNINGS = {
    "save": "overwrites what the monitor keeps", "reset": "The old values are lost", "tally": "nonvolatile memory",
}


class ProbeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "probe.json"
        patches = patch.object(probe, "REPLY_SECONDS", 0.001), patch.object(probe, "PAUSE_SECONDS", 0)
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_only_inquiries_that_a_1953md_answered(self):
        self.assertEqual({request.hex(" ").upper() for request in probe.INQUIRIES}, {
            "6E", "60 01", "60 03", "60 FF", "61 04", "62 01", "6B", "6B 95", "6C", "6D 10", "6D 11", "6D 80", "6D FF"})
        self.assertEqual(probe.INQUIRIES[0], b"\x6e")

    def test_it_shows_every_packet_and_asks_first(self):
        for answer in (None, "", "y", "no"):
            status, output, _ = run("--port", "virtual", "probe", "PVM-TEST", str(self.file), answer=answer)
            self.assertEqual(status, 1)
            self.assertIn("Nothing was sent", output)
            for packet in probe.packets(0x01):
                self.assertIn(packet.hex(" ").upper(), output)
        self.assertFalse(self.file.exists())
        self.assertEqual(run("probe", "PVM-TEST", str(self.file), answer="yes")[0], 2)

    def test_replies_are_recorded_undecoded(self):
        class Monitor(Script):
            def flush(self):
                self.rx = b""

        model = registry.model("PVM-20M7MDE").model
        monitor = Monitor(model, b"\x7e\x32", b"", b"\x05\x01")
        status, output, _ = run("--port", "virtual", "probe", "PVM-TEST", str(self.file), "--address", "02",
                                transport=monitor, answer="yes")
        self.assertEqual(status, 0)
        self.assertEqual(monitor.requests, list(probe.INQUIRIES))
        text = self.file.read_text(encoding="utf-8")
        self.assertNotIn("virtual", text)
        events = json.loads(text)["events"]
        self.assertEqual([(event["rx"], event["valid"]) for event in events[:3]],
                         [("02 04 41 02 7E 32 09", True), ("", False), ("02 04 41 02 05 01 B3", True)])
        status, _, errors = run("--port", "virtual", "probe", "PVM-TEST", str(self.file), transport=monitor,
                                answer="yes")
        self.assertEqual(status, 1)
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
