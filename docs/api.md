# Python API

```python
from pvm_serial.models import PVM1953MD
```

`pvm_serial.models` has a class for each model's name, without the hyphens. The six M2MD names are one class. Type checkers see a class when you import it from its own module, such as `pvm_serial.models.pvm_1953md`. That module also has the types that only that model uses.

| Function | Result |
| --- | --- |
| `pvm_serial.model("PVM-1953MD")` | The class for a name. Case, spaces and hyphens don't matter. Raises `UnknownModel` for any other name |
| `pvm_serial.known_models()` | A `KnownModel` for each name: `name`, `package`, `status` and `load()`. `status` is None for another package's model, whose code isn't imported until you call `load()` |

## Connect

`PVM1953MD(port, *, timeout=1.0, write_timeout=1.0, transport=None, allow_unverified=(), safe_mode=True)`

| Argument | Meaning |
| --- | --- |
| `port` | The serial device, such as `/dev/ttyUSB0` or `COM3` |
| `timeout` | Seconds to wait for each reply |
| `write_timeout` | Seconds that pyserial may take to send a request |
| `transport` | An object with the methods of `pvm_serial.transport.Transport`, in place of a port, for tests |
| `allow_unverified` | The names of the writes that you allow although nobody has verified them on this model |
| `safe_mode` | True refuses the writes that could do harm. Also a property that you can set at any time |

Use the object in a `with` block, or call `open()` and `close()`. Use one object for each port. Its lock covers each whole operation, so threads can share it.

## Every model

A method raises `UnsupportedOperation` when the model doesn't have it.

| Method | Result or effect |
| --- | --- |
| `get_status()` | The remote, input and switch readings. A part that the model doesn't have is None |
| `get_input()`, `set_input(monitor.Input.RGB_A)` | The selected input |
| `get_remote_status()` | Who controls the monitor |
| `get_switches()`, `set_tally(True)` | The switch flags, and the tally |
| `get_scan_mode()`, `set_scan_mode(ScanMode.NORMAL)` | Normal scan, overscan or underscan |
| `get_rgb_configuration()`, `set_rgb_configuration(0x69)` | The whole RGB byte: signal and sync, for RGB A and RGB B |
| `get_picture_settings()`, `set_picture(PictureControl.BRIGHTNESS, -20)` | The picture values. `set_chroma()`, `set_phase()`, `set_brightness()`, `set_aperture()`, `set_contrast()` and `set_volume()` are short forms |
| `inquire(request)` | The undecoded reply to one of the model's declared inquiries |
| `flush()` | Drop input that nobody has read, such as a late reply |
| `model` | The model's declaration: `names`, `status`, `reads`, `writes` with their evidence, addresses and serial settings |
| `capabilities` | The inputs, scan modes and picture limits, without opening a port |

`inquire()` refuses every request that the model doesn't declare as an inquiry, because it could be a write. Neither safe mode nor `allow_unverified` changes that.

## Models with more

| Method | PVM-1953MD | M2MD family | PVM-20M7MDE |
| --- | --- | --- | --- |
| `set_rgb_a_configuration(signal, sync)` | Yes | | |
| `get_sub_controls()`, `set_sub_control(control, value)` | | Yes | Its picture settings are the sub controls |
| `adjust_preset(control, change)` | | Yes | |
| `get_v_hold()`, `set_v_hold(value)` | | Yes | |
| `get_landing()`, `set_landing(value)` | | | Guarded |
| `get_white_balance()`, `set_white_balance(item, value)` | | Guarded | Guarded |
| `degauss()` | | Guarded | Guarded |
| `save(...)` | | Guarded | Guarded |
| `reset(...)` | | Guarded | Guarded |

Safe mode refuses the guarded setters. The PVM-1353MD and PVM-2053MD have the PVM-1953MD's methods. See the pages for the [PVM-1953MD](models/pvm-1953md.md), the [M2MD family](models/m2md.md) and the [PVM-20M7MDE](models/pvm-20m7mde.md).

## Results

A getter returns an `Observation`: the decoded `value`, the complete `raw_packet`, and `observed_at` in UTC. A code that the model doesn't know becomes None next to its raw number. The library keeps no state, so every getter asks the monitor.

A setter returns a `Change`:

| Field | Meaning |
| --- | --- |
| `requested` | What you asked for |
| `serially_reported` | The `Observation` that confirmed it. None for a command that nothing reads back, such as degauss |
| `acknowledgements_complete` | False when an acknowledgement was lost but the readback confirmed the change |
| `physically_verified` | Always None. Only a person or an instrument can see the screen |

## Errors

All of them derive from `PVMError`.

| Error | Meaning |
| --- | --- |
| `SafeModeError` | The write could do harm, and safe mode is on. Nothing was sent |
| `UnverifiedWrite` | Nobody has verified the write on this model, and you didn't allow it. Nothing was sent |
| `UnsupportedValue` | The value is outside the limits. `UnverifiedWrite` is a kind of `UnsupportedValue` |
| `UnsupportedOperation` | The model doesn't have this operation |
| `NegativeAcknowledgement` | The monitor refused. `code` is its error byte, and `reasons` names the bits as Sony's manuals do |
| `VerificationError` | The monitor acknowledged, but the readback differs |
| `UncertainWriteError` | No reply shows whether the write took effect. `observed` has the readback, if there was one |
| `ResponseTimeout`, `ChecksumError`, `UnexpectedResponse` | No reply, or a wrong one |
| `TransportError` | The port could not be opened, read or written |
| `UnknownModel`, `ModelLoadError` | No model has that name, or another package's model failed to load |

The library never repeats a write. After `UncertainWriteError` or a failure partway through several steps, read the state before you decide what to do. A relative step that is sent again can apply twice.

## Logging

Set the `pvm_serial.monitor` logger to DEBUG to see every packet. Each record has the fields `direction` and `packet_hex`. The command line's `--verbose` shows the same.

## Use in an application

Calls block, so make them from a worker thread. Show what you requested and what the monitor reports as two things. Mark a reading as old after a lost connection, an uncertain write or front panel use.

An application that runs its own exchanges can use the parts: `pvm_serial.protocol` has `build_frame` and `FrameReader`, `pvm_serial.transport` has `SerialTransport`, and `PVM1953MD.model.reads["input"]` has the request, reply shape and decoder.
