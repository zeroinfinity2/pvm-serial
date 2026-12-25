# Known limitations

## Every model

- Only the PVM-1953MD was tested, and only one monitor. See [the models](compatibility.md). The tests in this repository run without a monitor.
- The readback is what the monitor's serial side reports. After front panel or mini-DIN use, it can differ from the active input and the picture. The library doesn't keep or refresh readings.
- A change can take several steps, and a later one can fail after an earlier one applied. Read the state before you try again, because a relative step can apply twice.
- ACK and NAK don't say which request they answer, and a late reply looks like a new one to the same inquiry. Use one program for each port.
- The library doesn't switch a monitor between remote and local. Use its menu.

## PVM-1953MD

- **The picture limits are the values that were tried.** Volume accepts 0 to 255, brightness -127 to +127 and contrast -128 to +127. Chroma, phase and aperture accept 0 to 1. The monitor's menu goes from -128 to +127, and from 0 to 255 for volume and aperture. Wider limits need a test over serial.
- **Volume 255 is the monitor's maximum.** The library doesn't hold it lower. An application should.
- **The monitor doesn't report picture and volume changes made with its own buttons.** This was seen with volume and brightness. The readback keeps its old value, and the next change is added to that value, not to the one in the menu. So the picture or the volume can jump. If the readback already equals the target, the library sends nothing. See [the menu and the registers](models/pvm-1953md-picture.md#the-menu-and-the-registers).
- The library refuses to adjust a picture control whose current value is outside those limits or between two steps.
- Overscan and underscan at the same time wasn't tested. The library turns the other mode off first.
- `set_rgb_a_configuration()` reaches the three tested states. For the whole RGB byte, `65`, `69` and `6A` are verified.
- Direct picture writes with `41` had no confirmed effect, although the monitor acknowledged them.
- Geometry, calibration, the service menu, saving and factory reset aren't offered. Nobody has tried them on this model.

## Models that nobody has tried

- [M2MD family](models/m2md.md#where-the-manual-is-unclear): Sony's manual contradicts itself about the preset order, the remote inquiry, the preset step and the reset of single groups.
- [PVM-20M7MDE](models/pvm-20m7mde.md): the tally can't be read back, and each change is written to nonvolatile memory.
- [PVM-1353MD and PVM-2053MD](compatibility.md#pvm-1353md-and-pvm-2053md): everything is assumed from the PVM-1953MD.
