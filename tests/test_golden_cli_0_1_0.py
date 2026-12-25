"""What the 0.1.0 command line prints and returns, frozen in golden_cli_0_1_0.json.

Recorded from 0.1.0 (commit 42865ab), like test_golden_0_1_0.py. A later version may change
the command's name and add options before the subcommand; what follows them, the output
and the exit status stay as recorded.
"""

import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from pvm_serial import cli
from pvm_serial import monitor as driver
from test_golden_0_1_0 import Monitor, use_limits_of_0_1_0

PROGRAM = "pvm-serial"
OPTIONS = ("--model", "PVM-1953MD")  # What a later version needs before the 0.1.0 arguments.
GOLDEN = Path(__file__).resolve().parent / "golden_cli_0_1_0.json"
OPERATIONS = (
    "status", "capabilities", "input get", "input line-a", "input line-b", "input rgb-a", "input rgb-b",
    "input vga", "tally on", "tally off", "tally get", "scan get", "scan normal", "scan overscan",
    "scan underscan", "picture get", "picture set brightness -20", "picture set brightness -21",
    "picture set contrast 1", "picture set contrast 2", "picture set hue 0", "picture set volume loud",
    "rgb get", "rgb set-a rgb internal", "rgb set-a component external", "rgb set-a rgb external",
    "diagnostic reply-7b", "diagnostic everything", "",
)


def run(arguments, *, port=True, **state):
    monitor = Monitor(**state)
    stdout, stderr = io.StringIO(), io.StringIO()

    def transport(name, *settings):
        if name != "virtual":
            raise AssertionError("The port was not passed on")
        return monitor

    with patch.object(driver, "SerialTransport", transport), patch.object(driver, "monotonic", lambda: monitor.now), (
        contextlib.redirect_stdout(stdout)
    ), contextlib.redirect_stderr(stderr):
        try:
            status = cli.main([*OPTIONS, *(("--port", "virtual") if port else ()), *arguments])
        except SystemExit as exc:
            status = f"exit {exc.code}"
    found = {"status": status, "sent": monitor.log}
    for name, stream in (("stdout", stdout), ("stderr", stderr)):
        text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+\+00:00|datetime\.datetime\([^)]*\)", "TIME", stream.getvalue())
        # argparse words its refusals differently between Python versions.
        found[name] = "usage" if text.startswith("usage: ") else text.replace(PROGRAM, "PROGRAM")
    return found


def cases():
    found = {}
    for operation in OPERATIONS:
        found[operation] = run(operation.split())
        found[f"--json {operation}"] = run(["--json", *operation.split()])
    found["no port: status"] = run(["status"], port=False)
    found["no port: capabilities"] = run(["--json", "capabilities"], port=False)
    found["no reply: --timeout 0.2 input get"] = run(["--timeout", "0.2", "input", "get"], replies=[b""])
    found["not verified: --json tally on"] = run(
        ["--json", "tally", "on"], replies=[bytes.fromhex("02 03 41 01 04 B7")])
    found["not confirmed: --json input rgb-a"] = run(["--json", "input", "rgb-a"], replies=[b"", b""])
    found["refused: --json input rgb-a"] = run(
        ["--json", "input", "rgb-a"], replies=[bytes.fromhex("02 04 41 01 05 01 B4")])
    return found


class GoldenCliTests(unittest.TestCase):
    maxDiff = 4000

    def setUp(self):
        use_limits_of_0_1_0(self)

    def test_cases(self):
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        found = cases()
        self.assertEqual(list(found), list(golden))
        for name, expected in golden.items():
            with self.subTest(name):
                self.assertEqual(found[name], expected)


if __name__ == "__main__":
    if sys.argv[1:] == ["record"]:
        lines = ",\n".join(f" {json.dumps(name)}: {json.dumps(value)}" for name, value in cases().items())
        GOLDEN.write_text(f"{{\n{lines}\n}}\n", encoding="utf-8", newline="\n")
    else:
        unittest.main()
