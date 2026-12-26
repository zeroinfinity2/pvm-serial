"""The guide's screens for a terminal: what each step says, and reading the keyboard."""

from __future__ import annotations

import os
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .declaration import Evidence
from .guide import MENU, WHY_SKIPPED, Guide, Step, Test
from .types import PictureControl, ScanMode

READ_NAMES = {"remote": "Remote status", "input": "Input", "switches": "Scan and tally", "scan": "Scan",
              "rgb": "RGB", "picture": "Picture"}

LABELS = {
    "listed": "Test a monitor that pvm-serial lists", "unlisted": "Add a monitor that isn't listed",
    "quit": "Quit", "retry": "Try again", "port": "Choose another port", "model": "Choose another model",
    "report": "Save a report of this", "again": "Look again", "type": "Type a name",
    "yes": "Yes", "no": "No", "unsure": "I can't tell",
}
LABELS_FOR = {  # Where a step says it another way.
    "model": {"unlisted": "My model isn't here"},
    "menu": {"both": "REMOTE & LOCAL", "remote": "REMOTE, or REMOTE ONLY", "local": "LOCAL, or REMOTE OFF",
             "unknown": "I can't find it, or it says something else"},
    "no-reply": {"skip-remote": "Ask for the input instead. Sony's manual is unclear about the first inquiry",
                 "retry": "Check the cable and try again"},
    "local": {"retry": "Check again"},
    "settings": {"yes": "Yes, as far as I can tell", "no": "No, something is different", "unsure": "I don't know"},
    "go-on": {"go": "Continue to the tests", "report": "Stop here and save a report"},
    "match": {"go": "Continue to the tests", "report": "Save a report with the replies only"},
    "no-match": {"report": "Save a report with the replies"},
    "seen": {"nothing": "Nothing changed", "other": "Something else happened"},
    "lamp": {"unsure": "I can't tell (skips this test)"},
    "report": {"save": "Save", "quit": "Quit without saving"},
}


def _hex(raw: bytes) -> str:
    return raw.hex(" ").upper()


def _table(rows: Any) -> str:
    rows = list(rows)
    width = max((len(name) for name, _ in rows), default=0) + 3
    return "\n".join(f"  {name:<{width}}{text}" for name, text in rows)


def _start(data: dict) -> str:
    return f"""pvm-serial guide {data['version']}

This tool tests how your Sony PVM monitor answers over its RS-232 port.
At the end you get one report file to share. Nothing is uploaded for you.

  THIS GUIDE IS NEW. So far it has run on pretend monitors only, and nobody
  has used it with a real one. Yours may be the first. Watch the monitor,
  and stop if something looks wrong.

  KEEP THE MONITOR'S CABINET CLOSED. A CRT holds dangerous high voltage,
  even when it is switched off. You only need the connectors on the back.

  - The first part only asks questions. It isn't meant to change anything.
  - Before each change, you see what will be sent, and you decide.
  - After each change, the old setting is put back.
  - Factory reset, saving, white balance, landing and degauss are never used.
  - Press Ctrl+C at any time to stop. Nothing more is sent after that.

You need: the monitor switched on, an RS-232 cable or adapter, and a picture
on the screen. A color picture is best. Turn the sound off, or down, at its
source or at the speakers."""


def _model(data: dict) -> str:
    return ("Read the model name on the label at the back of the monitor.\n"
            "The tool can't find it out: some models give the same replies.\n"
            "Choose the exact name. A similar name can be a different monitor.")


def _port(data: dict) -> str:
    if not data["ports"]:
        return """This computer shows no serial ports.

  - Plug in the USB adapter, and look again.
  - Use an RS-232 adapter. A "TTL" adapter has the wrong voltage.
  - Some adapters need a driver from their maker."""
    return """Which port is the monitor's cable on?

Not sure? Unplug the adapter, look again, and see which one disappears.
Listing the ports doesn't open them. Your report won't contain the name."""


def _port_failed(data: dict) -> str:
    first = ("THE CONNECTION WAS LOST. No setting was changed." if data["lost"]
             else "THE PORT COULD NOT BE OPENED. Nothing was sent to it.")
    return f"""{first}

  - Check that the adapter is still plugged in.
  - Close other programs that use the port, such as a terminal program.
  - On Linux, your user may need permission. This is often the group "dialout"."""


def _inquiries(data: dict) -> str:
    return f"""Ready to ask the {data['model']} for its current settings.

An inquiry asks for a value and isn't meant to change anything. These are
the ones to send:

{_table((READ_NAMES[name], _hex(raw)) for name, raw in data['packets'])}

Send them?"""


PICTURE_NOTE = """
Compare the picture values with the numbers in the monitor's own menu. Some
monitors don't report what was changed with their own buttons.
"""


def _settings(data: dict) -> str:
    remote = data["remote"]
    rows = []
    if remote is not None:
        name = "a code we don't know" if remote.mode is None else remote.mode.name.replace("_AND_", " & ")
        rows.append(("REMOTE", f"{name} ({remote.code:02X})"))
        if remote.mode is None:
            rows.append(("", f"You said that the menu shows {MENU[data['menu']]}. The report has both."))
    rows += [(name.upper() if name == "rgb" else name.capitalize(), text) for name, text in data["settings"]]
    return f"""The monitor answered:

{_table(rows)}

These are your settings from before the test. They stay here on the screen,
and they go in the report. Each test puts back what the monitor answered.
{PICTURE_NOTE if data['picture'] else ''}
Do they match what you see on the monitor?"""


def _no_reply(data: dict) -> str:
    if data["garbled"]:
        first = "GARBLED REPLY. Something came back, but it was damaged."
        extra = "\n  - Damaged replies often mean a bad cable, or a \"TTL\" adapter."
    elif data["name"]:
        first = f"NO REPLY. The monitor didn't answer the inquiry: {READ_NAMES[data['name']].lower()}."
        extra = ""
    else:
        first, extra = f"NO REPLY at address {data['address']:02X}.", ""
    text = f"""{first}
No setting was changed. Nothing more is sent until you choose.

Check these, in this order:
  - Is the monitor switched on, and not in standby?
  - Is REMOTE set to REMOTE & LOCAL, or REMOTE, in the monitor's menu?
  - Is the cable in RS-232C? REMOTE 1 is a different connector.
  - Is it the right port?
  - Are the send and receive wires on the right pins? The hardware setup
    page of pvm-serial lists the monitor's pins.
  - Is it exactly the model you chose? Some models use another address.{extra}"""
    if data.get("next"):
        text += f"""

Another known monitor, the {' and '.join(data['next'])}, uses address {data['next_address']:02X}. The tool can ask
that monitor's inquiries there. You see them first. It tries no other address."""
    return text


def _no_fit(data: dict) -> str:
    received = data["received"]
    expected = "another kind of reply" if data["length"] is None else f"{data['length']} byte(s) of data"
    return f"""THIS REPLY DOESN'T FIT. The monitor answered, but not like a {data['model']}.
Nothing more is sent. No setting was changed.

  Asked for   {READ_NAMES[data['name']].lower()}: {_hex(data['sent'])}
  Expected    {expected}
  Received    {max(0, len(received) - 6)} byte(s) of data: {_hex(received)}

There are two possible reasons:
  - It's another model. Please check the label on the back again.
  - It is a {data['model']}, and our file for it is wrong. That is worth
    reporting!"""


def _inquiry_refused(data: dict) -> str:
    return f"""THE MONITOR REFUSED AN INQUIRY: {READ_NAMES[data['name']].lower()} (error code {data['code']:02X}).
Nothing more is sent. No setting was changed.

  - Is REMOTE set to REMOTE & LOCAL, or REMOTE, in the monitor's menu?
  - Is it exactly the model you chose? Please check the label again."""


def _local(data: dict) -> str:
    if data["unknown"]:
        first = f"""WE DON'T KNOW THIS REMOTE STATUS: {data['code']:02X}. The tool can't tell whether the monitor
takes commands, so it sends none. No setting was changed."""
    else:
        first = """THE MONITOR IS IN LOCAL. It won't take commands from the computer.
No setting was changed."""
    return f"""{first}

  - Open the monitor's on-screen menu.
  - Set REMOTE to REMOTE & LOCAL, or REMOTE.
  - Close the menu, and check again."""


def _why(reason: str) -> str:
    return WHY_SKIPPED.get(reason, reason)


def _tests(data: dict) -> str:
    return "These controls can be tested. Each change is put back before the next one." + _skipped(data)


def _tests_label(control: str, tests: list[Test]) -> str:
    mine = [test for test in tests if test.control == control]
    items = {"tally": "the red lamp", "rgb": "the setting of RGB A"}.get(control, ", ".join(test.item for test in mine))
    return f"{_control(control):<9}{len(mine)} test{'s' if len(mine) > 1 else ' '}   {items}"


def _skipped(data: dict) -> str:
    return "".join(f"\n  Skipped: {_control(name)}. {_why(reason)[0].upper()}{_why(reason)[1:]}."
                   for name, reason in data["skipped"])


def _control(name: str) -> str:
    return "RGB" if name == "rgb" else name.capitalize()


def _change(test: Test, value: object) -> str:
    return f"{test.title} {test.words(value)}"


def _expect(test: Test) -> str:
    """What the person should see."""
    if test.control == "input":
        return (f"the monitor switches to {test.item}. If nothing is connected there,\n"
                "  the screen goes blank. That's normal.")
    if test.control == "scan":
        return {
            ScanMode.OVERSCAN: "the picture gets a little larger, and its edges disappear.",
            ScanMode.UNDERSCAN: "the picture gets a little smaller, and you see its edges.",
            ScanMode.NORMAL: "the picture goes to its normal size.",
        }[test.new]
    if test.control == "tally":
        return f"the red tally lamp on the front goes {'on' if test.new else 'off'}."
    if test.control == "rgb":
        return ("the colors look wrong, or the picture rolls, until the old setting\n"
                "  is back. You see this only if RGB A is on the screen now. If it isn't,\n"
                "  answer \"I can't tell\".")
    item, up = test.head[0], test.new > test.old
    text = {
        PictureControl.CHROMA: f"the colors get {'stronger' if up else 'weaker'}.",
        PictureControl.PHASE: "the colors shift a little, for example skin tones.",
        PictureControl.BRIGHTNESS: f"the picture gets {'brighter' if up else 'darker'}.",
        PictureControl.APERTURE: f"the edges in the picture get {'sharper' if up else 'softer'}.",
        PictureControl.CONTRAST: f"the bright parts get {'brighter' if up else 'darker'}.",
        PictureControl.VOLUME: (
            f"the sound gets a little {'louder' if up else 'quieter'}. You may not hear it with\n"
            "  the sound down. Then look at the number in the monitor's menu, or answer\n"
            "  \"I can't tell\"."),
    }[item]
    if abs(test.new - test.old) == 1:
        text += ("\n  This is one small step, so you may not notice it. Then answer\n"
                 "  \"I can't tell\". That is a useful answer.")
    return text


def _test(data: dict) -> str:
    test = data["test"]
    if test.evidence is Evidence.VERIFIED:
        evidence = "verified on this model"
    else:
        known = "described by Sony" if test.evidence is Evidence.DOCUMENTED else "not certain"
        evidence = (f"{known}, and nobody has tried it on this model.\n            Source: {test.source}\n"
                    f"            Your yes allows \"{test.control}\" for this test only.")
    lines = [f"TEST {data['number']} of {data['total']}: {test.title.upper()}, {test.words(test.old)} to "
             f"{test.words(test.new)}", "", f"  Now       {test.words(test.old)}"]
    for label, packets, value in (("Change", test.change, test.new), ("Put back", test.back, test.old)):
        for number, raw in enumerate(packets):
            lines.append(f"  {label if number == 0 else '':<10}{_hex(raw)}"
                         + (f"   {test.words(value)}" if number == len(packets) - 1 else ""))
    lines.append(f"  Evidence  {evidence}")
    if test.warning:
        lines.append(f"  Careful   {test.warning}\n            This test makes 2 changes.")
    return "\n".join((*lines, "", f"  What to expect: {_expect(test)}", "",
                      "Make this change, and put the old setting back after your answer?",
                      "Anything but yes skips this test."))


def _reported(data: dict) -> str:
    if data["reported"] == "no readback":
        return "The monitor accepted it. It can't report this setting."
    return f"The monitor accepted it, and now reports: {data['reported']}."


def _seen(data: dict) -> str:
    return (f"  Sent. {_reported(data)}\n  That is only what the monitor says. Now look at the screen.\n\n"
            "What did you see?")


def _restored(data: dict) -> str:
    return f"  Put back. {_reported(data)}\n\nDoes the monitor look the way it did before?"


def _recorded(data: dict) -> str:
    result = data["result"]
    seen = {"changed": "it changed", "nothing": "nothing changed", "unsure": "you couldn't tell"}[result["person_saw"]]
    return (f"  Recorded.  Monitor: {result['monitor_reported']}, then {result['monitor_reported_after']}.  "
            f"You: {seen}.")


def _sound(data: dict) -> str:
    return """TURN THE SOUND OFF, OR FAR DOWN, before the next tests.

Do it at the source, at the amplifier, or by unplugging the audio cable.
Don't use the monitor's own volume: not every monitor reports a change that
was made there, and then the test would undo it.

Is the sound off, or far down? Anything but yes leaves these tests out."""


def _lamp(data: dict) -> str:
    return f"""TEST {data['number']} of {data['total']}: TALLY

  This monitor can't report whether its tally lamp is on.
  {data['warning']}

Is the red tally lamp on the front lit now?"""


STOPPED = {
    "interrupted": "STOPPED, as you asked. Nothing more is sent.",
    "person": "STOPPED, because you saw something unexpected. Nothing more is sent.",
    "no-answer": "STOPPED. The monitor didn't answer. Nothing more is sent.",
    "wrong-reply": "STOPPED. The monitor gave a reply that doesn't fit. Nothing more is sent.",
    "lost": "STOPPED. The connection was lost. Nothing more is sent.\nCheck the USB plug and the cable.",
    "changed": "STOPPED. A setting was changed by hand in the middle of the test, so the\n"
               "command was no longer the one you saw. Nothing more is sent.",
    "unchecked": "STOPPED. The monitor accepted the command, but refused to report the\n"
                 "setting afterwards. Nothing more is sent.",
}


def _stopped(data: dict) -> str:
    reason, test = data["reason"], data["test"]
    if reason == "mismatch":
        text = f"""STOPPED. The monitor reports something other than what was sent.
Nothing more is sent.

  Expected           {data['expected']}
  Monitor reports    {data['reported']}"""
    elif reason == "refused":
        text = f"""STOPPED. The monitor refused the command (error code {data['code']:02X}).
Nothing more is sent. The setting probably didn't change.
Has someone set the REMOTE menu to LOCAL?"""
    elif reason == "internal":
        text = (f"STOPPED. The tool itself failed ({data['error']}). Nothing more is sent.\n"
                "This is our mistake. Please report it.")
    else:
        text = STOPPED[reason]
    if test is None:
        text += "\n\nThere is nothing to put back. No change is left on the monitor."
    else:
        text += f"""

PUT THIS BACK BY HAND
  {_change(test, test.old).upper()}

  It may be at {test.words(test.new)} now{', or somewhere between the two' if test.control == 'picture' else ''}.
  {_by_hand(test)}

If the front controls don't respond, set REMOTE to LOCAL in the monitor's menu."""
        if data["listed"]:
            text += "\n\n" + _commands(test, data["listed"], data["port"])
    if data["total"]:
        text += f"\n\n{data['done']} of {data['total']} tests were finished."
        if data["done"]:
            text += " Their old settings were put back."
    return text


def _by_hand(test: Test) -> str:
    if test.control == "input":
        return "Use the input buttons on the front of the monitor."
    if test.control == "scan":
        return "Use the scan button on the front of the monitor, or its menu."
    if test.control == "tally":
        return "This is only the red lamp. It doesn't change the picture."
    if test.control == "rgb":
        return "Set the signal and sync of RGB A in the monitor's on-screen menu."
    return f"Use the {test.item} control on the front of the monitor, or its menu."


def _commands(test: Test, model: str, port: str) -> str:
    if os.name == "posix":
        port = shlex.quote(port)
    read = {"input": "input get", "scan": "scan get", "rgb": "rgb get", "picture": "picture get"}.get(
        test.control, "status")
    base = f"  pvm-serial --model {model} --port {port} "
    return ("Or, once the monitor answers again, use these two commands. The first one\n"
            "only reads. The second one puts the setting back:\n\n"
            f"{base}{read}\n{base}{' '.join(test.command)}")


def _probe(data: dict) -> str:
    packets = "\n".join("  " + _hex(raw) for raw in data["packets"])
    return f"""The {data['name']} isn't listed, so nobody has told us how it works.

The tool can ask it these {len(data['packets'])} inquiries, and compare the replies with
monitors we know: {', '.join(data['families'])}.
It won't try any other command, because an unknown one could be a factory reset.

Nobody can promise that your monitor treats all of these as harmless.

{packets}

Send them?"""


def _fit_rows(rows: list) -> str:
    return _table((family, f"{good} of {total} replies fit"
                   + (f". Different: {', '.join(name.replace('_', ' ') for name in misses)}" if misses else ""))
                  for family, good, total, misses in rows)


def _match(data: dict) -> str:
    alike = ""
    if data["alike"]:
        alike = (f"\n  - The {' and '.join(data['alike'])} are listed with the same commands, so\n"
                 "    the tool can't tell those apart.")
    return f"""CLOSEST MATCH: {data['family']}

{_fit_rows(data['rows'])}

How sure is this?
  - The replies have the same shape. That is a good sign, but not proof. The
    same command can still do something else on your monitor.{alike}

You can now run the same tests with these commands. On your monitor, all of
them are untested. You decide on each one."""


def _no_match(data: dict) -> str:
    rows = data["rows"]
    if data["several"]:
        first = "NO CLEAR MATCH. The replies fit more than one known monitor."
    elif rows[0][1]:
        first = f"NO CLEAR MATCH. The closest is the {rows[0][0]}, but not every reply fits."
    else:
        first = "NO MATCH. This monitor doesn't answer like any monitor we know."
    return f"""{first}

{_fit_rows(rows)}

That isn't enough to send it commands, so the tool won't. The replies are
still useful to someone who has the right manual.

To add this monitor, we need Sony's "Interface Manual for Programmers" for
it, or another source. If you know where to find one, put the link in the form.
Please don't attach the manual itself."""


def _report(data: dict) -> str:
    title = "Save what was recorded so far?" if data["stopped"] else "Save it in this folder?"
    names = "\n".join(f"  {name}" for name in data["files"])
    return f"""{data['text']}
{'-' * 78}
This is everything in the report. Your port name, home folder and user name
were left out. Read your own answers again: the report will be public.

{title}
{names}"""


def _saved(data: dict) -> str:
    tests = [test for test in data["tests"] if test["result"] == "finished"]
    saw = [test["person_saw"] for test in tests]
    text = ""
    if data["tests"]:
        text += (f"  {len(tests)} finished tests.  You saw the change: {saw.count('changed')}   "
                 f"No change: {saw.count('nothing')}   Couldn't tell: {saw.count('unsure')}\n\n")
    text += """This doesn't make the model "verified". A maintainer reads the report and
decides, and only for the values that you tried."""
    if data["drafts"]:
        text += """

You don't need to understand the two .py files. The report contains them too.
They mark every command as "unknown". Only a maintainer can change that."""
    have = "Replies from a model that isn't listed" if data["unlisted"] else (
        "A test of a model that is listed as untested")
    return f"""{text}

TO SEND IT
  1. Open this page. You need a GitHub account.
     {data['form']}
  2. Fill in the model: {data['model']}
  3. For "What do you have?", choose "{have}".
  4. Drag {data['name']} into the box
     called "Results". The "Packets" box may not take files.
  5. Submit the form. The report is then public.

Thank you! Please keep the cabinet closed."""


def _skip_line(question: str) -> Callable[[dict], str]:
    return lambda data: f"{question}\nPress Enter to skip."


SCREENS: dict[str, Callable[[dict], str]] = {
    "start": _start,
    "goal": lambda data: "What do you want to do?",
    "model": _model,
    "model-failed": lambda data: f"The package that offers the {data['name']} doesn't work. Choose another model.",
    "port": _port,
    "port-name": lambda data: "Type the port's name. For example: COM3 or /dev/ttyUSB0",
    "port-failed": _port_failed,
    "menu": lambda data: ("Open the monitor's on-screen menu and find REMOTE.\n\n"
                          "Set it to REMOTE & LOCAL. If your monitor only has REMOTE, use that.\n\n"
                          "What does it say now?"),
    "menu-local": lambda data: "In LOCAL, the monitor doesn't take commands. Please change the setting first.",
    "inquiries": _inquiries,
    "nothing-sent": lambda data: "Nothing was sent." if not data["earlier"] else "Nothing more was sent.",
    "settings": _settings,
    "difference": lambda data: "What is different?",
    "go-on": lambda data: ("This is recorded. The tests can only put back what the monitor answered, so the\n"
                           "picture controls and the volume are left out. Do you want to go on?"),
    "no-reply": _no_reply,
    "no-fit": _no_fit,
    "inquiry-refused": _inquiry_refused,
    "local": _local,
    "tests": _tests,
    "no-tests": lambda data: "There is nothing that can be tested and safely put back." + _skipped(data),
    "test": _test,
    "sound": _sound,
    "lamp": _lamp,
    "moved": lambda data: f"The {_control(data['test'].title)} setting was changed by hand. This test is skipped.",
    "seen": _seen,
    "restored": _restored,
    "recorded": _recorded,
    "describe": lambda data: "Nothing more is sent now. What did you see, in your own words?",
    "stopped": _stopped,
    "name": lambda data: (("That doesn't look like a model name.\n\n" if data["again"] else "")
                          + "What is the exact model name on the label? For example: PVM-14L2MD\n"
                            "Don't type the serial number."),
    "already-listed": lambda data: f"The {data['name']} is already listed. Its own commands are used.",
    "probe": _probe,
    "match": _match,
    "no-match": _no_match,
    "setup-adapter": lambda data: (
        "A few questions about your setup. Leave out names, addresses and serial\nnumbers, because the report will "
        "be public. Press Enter to skip a question.\n\nWhich adapter do you use? For example: FTDI USB to RS-232"),
    "setup-cable": _skip_line("Which cable? For example: straight 9-pin, or home-made with 3 wires"),
    "setup-picture": _skip_line("What was playing on the monitor? For example: a game console on RGB B"),
    "setup-notes": _skip_line("Anything else we should know?"),
    "report": _report,
    "saved": _saved,
}


def _label(step: Step, choice: str) -> str:
    label = LABELS_FOR.get(step.kind, {}).get(choice) or LABELS.get(choice)
    if step.kind == "model" and choice != "unlisted":
        return f"{choice:<13} {dict(step.data['known'])[choice]}"
    if step.kind == "port" and label is None:
        return f"{choice}   {dict(step.data['ports'])[choice]}".rstrip()
    if step.kind == "tests":
        return _tests_label(choice, step.data["tests"])
    if step.kind == "seen" and choice == "changed":
        return "It changed as expected"
    if choice == "address":
        return f"Ask at address {step.data['next_address']:02X}. You see the packets first"
    return _control(choice) if label is None else label


def _choose(step: Step) -> str:
    for number, choice in enumerate(step.choices, 1):
        print(f"  {number:>2}  {_label(step, choice)}")
    while True:
        answer = input("> ").strip()
        if answer.isdecimal() and 1 <= int(answer) <= len(step.choices):
            return step.choices[int(answer) - 1]
        print(f"Type a number from 1 to {len(step.choices)}.")


def _pick(step: Step) -> tuple[str, ...]:
    print()
    for number, choice in enumerate(step.choices, 1):
        print(f"  {number:>2}  {_label(step, choice)}")
    print("\nPress Enter for all of them, or type numbers, such as 1 3")
    while True:
        answer = input("> ").replace(",", " ").split()
        if all(word.isdecimal() and 1 <= int(word) <= len(step.choices) for word in answer):
            return tuple(step.choices[int(word) - 1] for word in answer) or step.choices
        print(f"Type numbers from 1 to {len(step.choices)}.")


def _write(files: dict[str, str]) -> bool:
    """Save the files, and never replace one. False if the person gives up."""
    folder = Path()
    while True:
        try:
            for name, text in files.items():
                target = folder / name
                if not (target.exists() and target.read_text(encoding="utf-8") == text):  # Saved a moment ago.
                    with target.open("x", encoding="utf-8") as output:
                        output.write(text)
        except (OSError, UnicodeError) as exc:
            print(f"\nThe files can't be saved there: {getattr(exc, 'strerror', None) or type(exc).__name__}.\n"
                  "Type another folder, or press Enter to give up. The report is still on the screen above.")
            answer = input("> ").strip()
            if not answer:
                return False
            folder = Path(answer).expanduser()
        else:
            print("\nSaved:", *(f"  {name}" for name in files), sep="\n")
            return True


def show(step: Step) -> Any:
    """Show one step and return the person's answer."""
    print("\n" + SCREENS[step.kind](step.data))
    if step.asks == "yes":
        return "yes" if input("Type yes: ").strip().lower() == "yes" else "no"
    if step.asks == "text":
        return input("> ")
    if step.asks == "pick":
        return _pick(step)
    if step.asks == "choose":
        print()
        answer = _choose(step)
        if step.kind == "report" and answer == "save" and not _write(step.data["files"]):
            return "quit"
        return answer
    return None


def run(guide: Guide) -> int:
    """Show every step until the end. Ctrl+C stops the run, and a second one leaves at once."""
    steps = guide.steps()
    answer, stop = None, False
    while True:
        try:
            step = steps.throw(KeyboardInterrupt()) if stop else steps.send(answer)
            stop = False
            answer = show(step)
        except StopIteration:
            return 1 if (guide.report["ended"] or "").startswith("stopped") else 0
        except (KeyboardInterrupt, EOFError):
            if steps.gi_frame is None:  # A second Ctrl+C may have come before the steps could say this.
                print(f"\nPUT THIS BACK BY HAND: {_change(guide.changed, guide.changed.old)}" if guide.changed else "")
                return 130
            stop = True
