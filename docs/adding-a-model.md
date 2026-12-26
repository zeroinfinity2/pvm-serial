# Add a model

A model is one Python file and its tests. The file says how to talk to the monitor, what it can do, and how anyone knows. The library does the rest: frames, replies, readback, refusals and the command line.

You need a source for every command: Sony's *Interface Manual for Programmers* for that model, or packets from a real one. [Test the monitor](testing-a-model.md) if you can. If its replies fit a known family, `pvm-serial guide` writes a first draft of the file and its tests. Without a source, open an issue instead of guessing.

## An example

This is an invented monitor. The code is [tests/example_model.py](../tests/example_model.py), and a test keeps the two the same.

```python
"""An invented monitor, the example in docs/adding-a-model.md."""

from enum import IntEnum

from pvm_serial import Evidence, InputStatus, Model, Monitor, Read, SerialSettings, Write


class Input(IntEnum):
    COMPOSITE = 0x01
    RGB = 0x02


def input_status(data: bytes) -> InputStatus:
    known = {member.value: member for member in Input}
    return InputStatus(known.get(data[0]), data[0])


class PVMEXAMPLE(Monitor):
    """Sony PVM-EXAMPLE. From Sony's manual, untested."""

    model = Model(
        names=("PVM-EXAMPLE",),
        serial=SerialSettings(baudrate=4800, bytesize=8, parity="N", stopbits=1),
        monitor_address=0x03,
        controller_address=0x41,
        reply_offset=0x10,
        reads={"input": Read(b"\x60", input_status, Evidence.DOCUMENTED, "0-000-000-00, p. 7", length=1)},
        writes={
            "input": Write(lambda selected: bytes((0x21, selected)), Evidence.DOCUMENTED, "0-000-000-00, p. 5"),
            "erase": Write(lambda: b"\x4e", Evidence.DOCUMENTED, "0-000-000-00, p. 9", harmful=True,
                           warning="It erases the stored settings."),
        },
        inputs=Input,
    )

    def erase(self):
        """Erase the stored settings. Safe mode refuses this."""
        return self._send(self._encoder("erase")(), True)
```

That is a complete model. It works like the others:

```python
with PVMEXAMPLE("/dev/ttyUSB0", allow_unverified={"input"}) as monitor:
    monitor.set_input(Input.RGB)
```

## The declaration

| Field of `Model` | What to declare |
| --- | --- |
| `names` | Every model name that this declaration covers. Use several names only if one source covers them all |
| `serial` | Baud rate, data bits, parity (`"N"`, `"E"` or `"O"`) and stop bits |
| `monitor_address`, `controller_address` | The two address bytes of a request |
| `reply_offset` | A reply's command minus its request's command. It is `10` hexadecimal on every known model |
| `reads` | A `Read` for each inquiry |
| `writes` | A `Write` for each command |
| `inputs` | An enum. Each value is the code that the `input` read reports |
| `scan_modes` | The `ScanMode` values that the monitor has |
| `picture` | The `PictureLimits` of each `PictureControl`. Give `max_step` for relative steps, or None if the monitor takes the value itself |
| `picture_across_zero` | The controls that may go from below zero to above it, or back, in one relative step. The others stop at zero on the way |
| `diagnostics` | An enum of inquiries whose replies nobody can decode yet |
| `pause_after_nak` | Seconds to wait after a NAK, if the source asks for it |

Leave out what the monitor doesn't have. Those methods then raise `UnsupportedOperation`.

The methods that every model shares use these names:

| Name | `Read` decodes to | `Write` encodes |
| --- | --- | --- |
| `input` | `InputStatus` | An input |
| `remote` | `RemoteStatus` | |
| `switches` | `SwitchStatus` | |
| `tally` | | True or False |
| `scan` | | A `ScanMode`, and True or False. It is one switch for each mode |
| `rgb` | `RGBConfiguration` | A byte |
| `picture` | Something that a `PictureControl` indexes, with `PictureValue` items | A `PictureControl`, and a step or a value |

`pvm_serial.common` has encoders and decoders that several models share. Use them only where your source shows the same bytes.

Set `length` and `prefix` of a `Read` to what the source says, so that a wrong reply is refused.

## Evidence

Each `Read` and `Write` needs its evidence and a source.

| Evidence | Use it for | Source |
| --- | --- | --- |
| `VERIFIED` | Packets were recorded and a person saw the result on this model | The capture file |
| `DOCUMENTED` | Sony describes it for this model, and nobody has tried it | Document number and page |
| `UNKNOWN` | You assume it, or the manual can be read in two ways | The reason |

If the evidence covers only some values, list them in the write's `values`. The rest are `UNKNOWN`. The model's label comes from this evidence. Put the same label in the class's docstring.

Never raise the evidence because a similar model behaves that way. If a manual contradicts itself, say so on the model's page, with the reading you used and the other one. If the unclear byte belongs to a command that changes stored data, leave it out.

For a model that you can only assume to be the same as another, `assumed_from()` copies a declaration and marks everything `UNKNOWN`. See [pvm_1953md_siblings.py](../src/pvm_serial/models/pvm_1953md_siblings.py).

## Commands that could do harm

Mark a write `harmful=True` if it could change the calibration, the stored settings or the hardware, and say why in `warning`. Safe mode then refuses it until the caller turns safe mode off, even after someone verifies it:

```python
with PVMEXAMPLE("/dev/ttyUSB0", allow_unverified={"erase"}) as monitor:
    monitor.safe_mode = False
    monitor.erase()
    monitor.safe_mode = True
```

`warning` alone, without `harmful`, shows its text in refusals and in the command line's help. The PVM-20M7MDE's tally uses it.

## Methods of your own

Add or replace a method when the monitor works differently. Four helpers do the work:

| Helper | Use |
| --- | --- |
| `self._read(name)` | Make a declared read |
| `self._encoder(name, value)` | Get a write's encoder. It refuses what safe mode or the evidence doesn't allow, so call it before you send anything |
| `self._change(request, requested, expected, readback)` | Send a write and confirm it. Hold `self._lock` around it |
| `self._send(request, requested)` | Send a write that nothing can read back |

`Observation.map()` takes one part out of a reading for the readback. To offer the method on the command line, add it in `add_commands()`. [pvm_20m7mde.py](../src/pvm_serial/models/pvm_20m7mde.py) shows all of this.

## In this repository

1. Put the file in `src/pvm_serial/models/`, with a name that starts with `pvm_`. The library finds it by itself.
2. Add tests of the exact bytes for each read and write, with the page or capture that they come from. [tests/test_models.py](../tests/test_models.py) has a table for that. Its first class checks every model for you, except that `calls()` needs an example for each new write name.
3. Add the model to the README's table and to `STATUS` in [tests/test_registry.py](../tests/test_registry.py), and write a page in `docs/models/`.
4. Open a pull request. Don't add Sony's documents or copy their text.

## In your own package

Offer the class as an entry point, one for each name:

```toml
[project]
name = "my-pvm"
dependencies = ["pvm-serial>=0.3,<0.4"]

[project.entry-points."pvm_serial.models"]
"PVM-EXAMPLE" = "my_pvm:PVMEXAMPLE"
```

After you install the package, `pvm_serial.model("PVM-EXAMPLE")` and `pvm-serial --model PVM-EXAMPLE` find it. Your code is imported only when someone loads the model or runs `pvm-serial models`. If the import fails, the error names your package, and the other models still work. A package can't replace a built-in name.
