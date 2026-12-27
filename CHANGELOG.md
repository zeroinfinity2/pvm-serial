# Changelog

## Unreleased

- Add `pvm-serial guide`. It tests a listed monitor, or compares an unlisted one with the known families, step by step. It shows each change before it sends it, puts the old setting back, and writes one report to share. For an unlisted model it also drafts the model file and its tests. It has run on pretend monitors only: nobody has used it with a real one yet.
- Document that the adapter used on the PVM-1953MD, a Sabrent CB-FTDI, plugs straight in, without a crossed cable, and that Sony's pin names are probably those of the computer's side.

The library and the PVM-1953MD behave as in 0.3.0.

## 0.3.0

**Volume can now go up to 255, the monitor's maximum. Set a lower limit in your application.**

- PVM-1953MD: accept volume and aperture from 0 to 255, chroma, phase and contrast from -128 to +127, and brightness from -127 to +127, as tried on the monitor. The PVM-1353MD and PVM-2053MD, assumed from it, take the same limits.
- PVM-1953MD: move every picture control by up to 127 in one step. Brightness and contrast also cross zero in one step. Chroma and phase stop there on the way.
- Add `Model.picture_across_zero`. Without it, a relative step still stops at zero.
- Document that the PVM-1953MD doesn't report changes made with its own buttons.

## 0.2.0

The package is now **pvm-serial**, a library for several PVM models. The PVM-1953MD behaves as in 0.1.0.

- Add models as modules, here or in another package, and find them by name.
- Add the PVM-14M2MD and PVM-20M2MD (U, E and A) and the PVM-20M7MDE, from Sony's manuals. Nobody has tried them.
- Add the PVM-1353MD and PVM-2053MD, assumed from the PVM-1953MD. Nobody has tried them.
- Refuse a write that nobody has verified on that model, unless you allow it by name with `allow_unverified` or `--allow-unverified`.
- Add safe mode, on by default. It refuses factory reset, saving, white balance, landing and degauss.
- Add `set_rgb_configuration()` and `rgb set` for the whole RGB byte. On the PVM-1953MD, `65`, `69` and `6A` are verified.
- Add `inquire()`, `flush()`, the names of a NAK's error bits, and the `models` and `probe` commands.

### Move from 0.1.0

0.1.0 was never on PyPI. There is no alias for its names.

| 0.1.0 | 0.2.0 |
| --- | --- |
| `pip install` of `pvm-1953md-serial` | `pip install pvm-serial` |
| `from sony_pvm import PVM1953MD, Input, RemoteMode` | `from pvm_serial.models.pvm_1953md import PVM1953MD, Input, RemoteMode` |
| `from sony_pvm import ScanMode` and the other shared types and errors | `from pvm_serial import ScanMode` |
| `sony_pvm.models.PictureSettings` | `pvm_serial.models.pvm_1953md.PictureSettings` |
| `sony_pvm.diagnostics` | `pvm_serial.models.pvm_1953md` |
| `sony_pvm.protocol.MONITOR`, `CONTROLLER` | `PVM1953MD.model.monitor_address`, `controller_address` |
| `sony_pvm.commands.INPUT_QUERY` and the other queries | `PVM1953MD.model.reads["input"].request` |
| `SerialTransport(port, write_timeout)` | `SerialTransport(port, write_timeout, PVM1953MD.model.serial)` |
| `sony-pvm --port ...` | `pvm-serial --model PVM-1953MD --port ...` |
| The logger `sony_pvm.client` | `pvm_serial.monitor` |

The decoders `input_status`, `remote_status` and `picture_settings` are in `pvm_serial.models.pvm_1953md`, and take the reply's data instead of its frame.

## 0.1.0

- Add the typed RS-232 driver, command-line tool and read-only diagnostics.
- Support input, tally, scan, remote status, RGB A configuration and bounded picture and audio adjustments.
- Preserve captured protocol evidence and experiments with an index and a sanitization manifest.
- Add offline packet and simulator tests and a Linux, Windows and macOS CI matrix.
