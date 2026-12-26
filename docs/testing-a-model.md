# Test a model and report the result

A test on a real monitor is what moves an operation to "verified". You need the monitor, an RS-232 adapter and someone watching the screen. Read [hardware setup](hardware-setup.md) first, and keep the cabinet closed.

## The easy way: the guide

```sh
pvm-serial guide
```

**The guide is new. So far it has run on pretend monitors only, and nobody has used it with a real one.** Watch the monitor, and stop with Ctrl+C if something looks wrong.

The guide does the steps below with you. It asks for the port and the model, and checks the monitor's REMOTE setting. It then tests the input, scan, tally, RGB and picture controls, one at a time.

- **You decide.** Before each change you see the exact packets. One yes covers the change and putting the old setting back.
- **It stops when something is wrong.** After a missing or unexpected reply, a refusal or Ctrl+C, it sends nothing more. It then shows what to put back by hand.
- **It keeps picture changes modest.** A picture control moves by a fifth of the range in the model's file, and then goes back.
- **It keeps the volume low.** It asks you to turn the sound off or down first. It moves the volume by 5 at most, and never sets it above 10, or above a tenth of a shorter scale. If the monitor reports a higher volume, or none, it leaves the volume alone.
- **It leaves out what it can't put back:** a setting with an unknown code or outside the limits, picture controls when the monitor's answers don't match what you see, and controls whose readback Sony's manual leaves unclear.
- **It keeps two answers apart:** what the monitor reported, and what you saw. "I can't tell" is a useful answer.
- **It writes one report.** Your port's name, home folder and user name are left out. You see the whole report before it is saved. Drag the file into the form's **Results** box.

For a monitor that isn't listed, choose "Add a monitor that isn't listed". The guide sends the 13 inquiries of the probe, and carries on if some get no reply. If all of them get no reply, it offers the inquiries of the PVM-20M7MDE at address `02`, and tries no other address. It offers tests only if every reply fits exactly one known family. Even then, the match is a hint: the shape of a reply doesn't show what a command does. The guide also drafts a model file and tests, with everything marked `unknown`.

The rest of this page is for testing by hand.

## 1. Start with inquiries

An inquiry asks for a value and isn't meant to change anything. For a listed model:

```sh
pvm-serial --model PVM-20M7MDE --port /dev/ttyUSB0 --verbose status
```

For a model that isn't listed, or when `status` gets no answer, use the probe:

```sh
pvm-serial --port /dev/ttyUSB0 probe PVM-XXXX probe.json
```

The probe sends 13 inquiries that a PVM-1953MD answered. It shows each packet and asks before it sends. It saves the raw replies and doesn't interpret them. The file doesn't contain the port's name. Nobody can promise that another model treats all of these as harmless.

The probe uses the monitor address `01`. For a monitor like the PVM-20M7MDE, add `--address 02`.

## 2. Try the everyday controls, one at a time

Write down the current setting. Allow only the operation you are testing, and watch the screen:

```sh
pvm-serial --model PVM-20M7MDE --port /dev/ttyUSB0 --allow-unverified input input line-a
```

Then set it back. Try input, scan, tally, the RGB byte and the picture controls. Stop when something does what you didn't expect, and note it. A failed test is useful too.

## 3. Leave the guarded commands

You don't need to test white balance, landing, degauss, saving or factory reset. They can change the monitor's calibration or its memory for good, and safe mode refuses them. If you decide to try one, write down every value first.

## 4. Report it

[Open the model form](https://github.com/zeroinfinity2/pvm-serial/issues/new?template=new-model.yml) with:

- the model name and the monitor's REMOTE menu setting
- the adapter and cable
- the guide's report, the probe file, or the `--verbose` output
- for each control: the command, what the library reported, what you saw on the screen, and whether you could set it back

Remove port names, serial numbers and anything else you want to keep private.

## How an entry becomes verified

An operation becomes `verified` when a report has the packets that were sent and received, and a person saw the result on the monitor. The change adds the capture, names it as the operation's `source`, and lists the values that were tried. Values that nobody tried stay `unknown`. See [add a model](adding-a-model.md#evidence).
