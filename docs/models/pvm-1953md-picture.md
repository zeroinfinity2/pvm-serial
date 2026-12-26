# PVM-1953MD picture and audio controls

The setter bounds below are the range of the monitor's own menu, except for brightness −128, which wasn't tried.

**Volume 255 is the monitor's maximum, and the library allows it.** Set your own lower limit in an application.

**The monitor doesn't report changes made with its own buttons.** See [the menu and the registers](#the-menu-and-the-registers) before you build a control on these values.

## Inquiry registers

`62 01` returns reply `72` with 13 data bytes. The first byte is `01` in the verified block. The following six big-endian words have per-register neutral offsets.

```text
01 08 00 08 00 08 00 00 00 08 00 00 00
```

| Parameter | `47` selector | Zero-based offsets | Neutral word | Setter bounds | Range in the menu |
| --- | --- | --- | --- | --- | --- |
| Chroma | `01` | 1–2 | `0800` | −128…+127 | −128…+127 |
| Phase | `02` | 3–4 | `0800` | −128…+127 | −128…+127 |
| Brightness | `04` | 5–6 | `0800` | −127…+127 | −128…+127 |
| Aperture | `08` | 7–8 | `0000` | 0…255 | 0…255 |
| Contrast | `10` | 9–10 | `0800` | −128…+127 | −128…+127 |
| Volume | `80` | 11–12 | `0000` | 0…255 | 0…255 |

The tested changes move the selected register by `0010` per integer step. The driver returns the raw word and, when the difference from neutral is a multiple of 16, a signed integer step count. An unaligned word produces `steps=None`. The operator read the ranges in the last column from the PRESET ADJUST menu. What a step past an end does wasn't tested, and neither were negative aperture and volume targets.

On December 24, 2026, volume was moved from 0 to 10, brightness from 0 to 39, and contrast from 0 to 30 and from 0 to −20, by one step at a time. After each step the register read as expected and the operator saw the same number in the PRESET ADJUST menu. [Range capture](../../research/captures/pvm_picture_range_test_20261224_201319.json)

Later that day volume went 0, 127, 254, 255, 128, 1, 0, brightness 0, 127, 0, −127, −1, 0, contrast, chroma and phase 0, 127, 0, −127, −128, −1, 0, and aperture 0, 127, 0, 127, 200, 255, 128, 1, 0, in steps of up to 127. The operator saw each of those in the menu too, except the last aperture 1 and the zeros at the end, which were only read back. A second phase run was stopped at its first step, to 127: the register read as expected, but the operator didn't confirm it in the menu. Why wasn't established. The same step had been confirmed a minute before. The other values inside the bounds follow from the encoding and weren't tried one by one. [Full range capture](../../research/captures/pvm_picture_full_range_test_20261224_205519.json)

## The menu and the registers

With volume at 0 in both places, the operator set it to 5 in the PRESET ADJUST menu with the monitor's buttons. `62 01` still reported 0. Brightness had shown the same difference on December 16. The other parameters weren't tried. [Range capture](../../research/captures/pvm_picture_range_test_20261224_201319.json) · [Research notes](pvm-1953md-research.md#local-state-and-serial-state)

After someone has used the menu:

- A reading can be wrong, and nothing in it says so.
- A step lands at the register's value plus the change, whatever the menu shows. With the menu at 4 and the register at 0, a volume step of +1 gave 1, not 5. In the brightness test the menu went from 0 to 16, because the register held 15. [Full range capture](../../research/captures/pvm_picture_full_range_test_20261224_205519.json)
- If somebody turned the volume down in the menu, the next step brings the old, louder value back.
- A setter sends nothing when the register already holds its target, even if the menu shows another number.

## Relative writes and absolute targets

`47 SELECTOR HIGH LOW` uses the observed encoding `(delta * 16) & 0x0FFF`. The word is sent most significant byte first.

| Integer delta | Encoded bytes | Physical coverage |
| --- | --- | --- |
| +1 | `00 10` | All six parameters. Repeatedly for volume, brightness and contrast |
| −1 | `0F F0` | All six parameters. Repeatedly for brightness and contrast |
| +20 | `01 40` | Brightness, restoring −20 to 0 |
| −20 | `0E C0` | Brightness, taking 0 to −20 |
| +9…+30 | `00 90`…`01 E0` | Contrast: +9, +18, +25, +27 and +30 |
| −7…−50 | `0F 90`…`0C E0` | Contrast: −7, −12, −40 and −50 |
| +17…+39 | `01 10`…`02 70` | Brightness: +17, +32 and +39 |
| −37…−59 | `0D B0`…`0C 50` | Brightness: −37 and −59 |
| +126, +127, −127 | `07 E0`, `07 F0`, `08 10` | Brightness |
| +127, −127 | `07 F0`, `08 10` | Contrast, chroma, phase and aperture |
| +5, −3, −7 | `00 50`, `0F D0`, `0F 90` | Volume |
| +127, −127 | `07 F0`, `08 10` | Volume |

The manual for the related [M2MD family](m2md.md) puts an 8-bit value in bits 11 to 4 of each preset word (p. 9). That fits the step of `0010` and the ranges in the menu.

The driver reads the starting word before writing, checks both endpoints against the write policy, and verifies every relative step by querying the selected register. One step moves a control by up to 127, the largest positive change that the encoding holds. Brightness and contrast also cross neutral in one step. For chroma and phase that wasn't tried, so they stop at neutral on the way.

On December 24, 2026, contrast went 0, 30, −20, 7, 0, −12, 13, 22, −18, 0, brightness went 0, 39, −20, 12, 29, −8, and volume went 0, 5, 10, 3, 0, each in one step. The operator saw every value in the menu, and each step took 80 ms with its readback. [Jump capture](../../research/captures/pvm_picture_jump_test_20261224_203144.json) The largest steps across neutral were −50 for contrast and −59 for brightness.

A target already reported by the monitor requires no write. ACK loss is followed by readback, with no automatic repeat of the write.

The relative research recorded an ambiguous early fractional-looking attempt. Fractional precision is **Unresolved**. Brightness also had a serial value well outside the release's write envelope after that experiment. The API keeps such readings and refuses automated moves from them. Use the [research notes](pvm-1953md-research.md) and [evidence index](../../research/evidence-index.md) for the capture sequence.

## Direct absolute hardware command

The PVM-14M2MDU reference describes `41` as preset data setting, with `01` as its first data byte. The PVM-1953MD behavior is **Unresolved**. [Sony related-model interface manual, printed page 9](https://consolemods.org/wiki/images/2/20/PVM-14M2MDU.11E.pdf#page=9)

| Payload tried | Result |
| --- | --- |
| `41 01 04 07 80` | NAK with `01` |
| `41 04 07 F0` | ACK, no observed change |
| `41 04 08 00` | ACK, serial and on-screen brightness remained at +1 |

The two ACKs show apparent recognition. In the last run a verified relative −1 restored zero. The production driver uses the read–adjust–verify path. [First absolute attempt](../../research/captures/pvm_brightness_test_20261216_143118.json) · [ACK at neutral](../../research/captures/pvm_absolute_brightness_test_20261216_151514.json) · [ACK at +1](../../research/captures/pvm_absolute_zero_test_20261216_151709.json)
