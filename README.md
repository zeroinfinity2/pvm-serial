# pvm-serial

A Python library and command-line tool that controls Sony PVM monitors through their RS-232C port. Each monitor model is a module, and new models can be added here or in another package.

One model, the PVM-1953MD, was tested on a real monitor. The others come from Sony's manuals or from a similar model, and **nobody has tried them**.

| Model | Status | Based on |
| --- | --- | --- |
| PVM-1953MD | **Verified on hardware** | Tests on one monitor, with [recorded packets](https://github.com/zeroinfinity2/pvm-serial/blob/main/research/evidence-index.md) |
| PVM-14M2MDU, PVM-14M2MDE, PVM-14M2MDA, PVM-20M2MDU, PVM-20M2MDE, PVM-20M2MDA | **From Sony's manual, untested** | [Sony 3-861-699-11](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/models/m2md.md) |
| PVM-20M7MDE | **From Sony's manual, untested** | [Sony 3-810-592-11](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/models/pvm-20m7mde.md) |
| PVM-1353MD, PVM-2053MD | **Assumed from a similar model, untested** | [The PVM-1953MD's declaration](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/compatibility.md#pvm-1353md-and-pvm-2053md) |

If you have a PVM and a cable, `pvm-serial guide` [tests it with you](#test-your-monitor), step by step. If it is one of the untested models, [your test can change its status](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/testing-a-model.md). A model that isn't listed isn't supported, and there is no general mode that writes to it.

## Install

You need Python 3.11 or later.

```sh
python -m pip install pvm-serial
```

Connect an RS-232 adapter to the monitor's RS-232C port, and set its on-screen REMOTE menu to **REMOTE & LOCAL**. See [hardware setup](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/hardware-setup.md) for the cable and the port settings.

**CRT electrical hazard.** Keep the cabinet closed. A CRT holds dangerous high voltage. Serial control needs only the rear connectors.

## Test your monitor

```sh
pvm-serial guide
```

**This guide is new. So far it has run on pretend monitors only, and nobody has used it with a real one.** Watch the monitor, and stop with Ctrl+C if something looks wrong.

It asks you for everything it needs, so you don't have to read any code. It starts with inquiries. Before each change it shows what it will send, and it needs your yes. It asks what you saw on the screen, and then puts the old setting back. It never uses what [safe mode](#safe-mode) guards. It asks you to turn the sound down, and never sets a volume above 10. At the end you get one report file, and it tells you how to [send it](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/testing-a-model.md).

It also works for a model that isn't listed. It compares the monitor's replies with the known ones, and offers changes only if every reply fits exactly one of them.

## First use

```python
from pvm_serial import ScanMode
from pvm_serial.models import PVM1953MD

with PVM1953MD("/dev/ttyUSB0") as monitor:
    status = monitor.get_status()
    print(status.remote.value.mode, status.input.value.selected)

    monitor.set_input(monitor.Input.RGB_B)
    monitor.set_scan_mode(ScanMode.NORMAL)

    change = monitor.set_brightness(-20)
    print(change.requested, change.serially_reported.value)
```

A setter sends its command, waits for the acknowledgement and reads the setting back. It raises an error if the readback doesn't match. The readback is what the monitor's serial side reports. After someone uses the front panel, it can differ from the picture.

You can also choose a model by name:

```python
import pvm_serial

for known in pvm_serial.known_models():
    print(known.name, known.status, known.package)

Monitor = pvm_serial.model("PVM-1953MD")
```

The [API page](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/api.md) covers every method, result and error.

## Untested commands

The library refuses a write that nobody has verified on that model, and sends nothing. You can allow one by its name:

```python
from pvm_serial.models import PVM20M2MDU

with PVM20M2MDU("/dev/ttyUSB0", allow_unverified={"input"}) as monitor:
    monitor.set_input(monitor.Input.LINE_A)
```

There is no way to allow everything at once. Reading is always allowed.

## Safe mode

Some commands could do harm: factory reset, saving to nonvolatile memory, white balance, beam landing and degauss. Safe mode refuses them, and it is on by default. Turn it off for one job, then back on:

```python
with PVM20M2MDU("/dev/ttyUSB0", allow_unverified={"degauss"}) as monitor:
    monitor.safe_mode = False
    monitor.degauss()
    monitor.safe_mode = True
```

Safe mode asks "could this do harm?", and `allow_unverified` asks "has anyone tried this?". An untested command that could do harm needs both. The setting belongs to one monitor object, and nothing else can change it.

The PVM-1953MD has no such commands.

## Command line

```sh
pvm-serial models
pvm-serial --model PVM-1953MD --port /dev/ttyUSB0 status
pvm-serial --model PVM-1953MD --port /dev/ttyUSB0 input rgb-b
pvm-serial --model PVM-1953MD --port /dev/ttyUSB0 scan normal
pvm-serial --model PVM-1953MD --port /dev/ttyUSB0 picture set brightness -20
pvm-serial --model PVM-1953MD --port /dev/ttyUSB0 rgb set 69
pvm-serial --model PVM-1953MD --port COM3 --json status
```

`pvm-serial --model PVM-20M7MDE --help` lists what that model offers. Options go before the subcommand. `--allow-unverified NAME` and `--safe-mode off` apply to that one command. Results go to stdout. Errors go to stderr with a nonzero exit status.

## Limits to know about

On the PVM-1953MD, volume and aperture accept 0 to 255, chroma, phase and contrast -128 to +127, and brightness -127 to +127. That is the range of the monitor's own menu, except for brightness -128, which wasn't tried. Volume 255 is the monitor's maximum, so set a lower limit in your application. The PVM-1953MD doesn't report changes made with its own buttons, so the next change over serial can make the picture or the volume jump. See [known limitations](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/known-limitations.md).

## Documentation

- [Hardware setup](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/hardware-setup.md)
- [Python API](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/api.md)
- [Models, sources and differences](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/compatibility.md)
- [Test a model and report the result](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/testing-a-model.md)
- [Add a model](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/adding-a-model.md)
- [Serial protocol](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/protocol.md)
- [Known limitations](https://github.com/zeroinfinity2/pvm-serial/blob/main/docs/known-limitations.md)
- [Contributing](https://github.com/zeroinfinity2/pvm-serial/blob/main/CONTRIBUTING.md) and [changelog](https://github.com/zeroinfinity2/pvm-serial/blob/main/CHANGELOG.md)

The library and its documentation are under the MIT license. The [research archive](https://github.com/zeroinfinity2/pvm-serial/blob/main/research/README.md) states the origin and rights of the PVM-1953MD captures. Sony and Trinitron are trademarks of Sony. This project isn't connected to Sony.
