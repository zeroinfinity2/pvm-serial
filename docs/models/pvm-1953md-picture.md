# PVM-1953MD picture and audio controls

**The setter bounds below are the values that were tried, not the monitor's range.** No end was found. Wider bounds need a test on the monitor.

**The monitor doesn't report changes made with its own buttons.** See [the menu and the registers](#the-menu-and-the-registers) before you build a control on these values.

## Inquiry registers

`62 01` returns reply `72` with 13 data bytes. The first byte is `01` in the verified block. The following six big-endian words have per-register neutral offsets.

```text
01 08 00 08 00 08 00 00 00 08 00 00 00
```

| Parameter | `47` selector | Zero-based offsets | Neutral word | Setter bounds |
| --- | --- | --- | --- | --- |
| Chroma | `01` | 1–2 | `0800` | 0…1 |
| Phase | `02` | 3–4 | `0800` | 0…1 |
| Brightness | `04` | 5–6 | `0800` | −20…+39 |
| Aperture | `08` | 7–8 | `0000` | 0…1 |
| Contrast | `10` | 9–10 | `0800` | −20…+30 |
| Volume | `80` | 11–12 | `0000` | 0…10 |

The tested changes move the selected register by `0010` per integer step. The driver returns the raw word and, when the difference from neutral is a multiple of 16, a signed integer step count. An unaligned word produces `steps=None`. Negative aperture and volume targets remain untested. Hardware saturation limits remain unmapped.

On December 24, 2026, volume was moved from 0 to 10, brightness from 0 to 39, and contrast from 0 to 30 and from 0 to −20, by one step at a time. After each step the register read as expected and the operator saw the same number in the PRESET ADJUST menu. The operator ended the runs there. The register also took brightness 40 and contrast 31 and −21, but nobody confirmed those in the menu, so they are outside the bounds. Brightness wasn't stepped through the values between −20 and 0. [Range capture](../../research/captures/pvm_picture_range_test_20261224_201319.json)

## The menu and the registers

With volume at 0 in both places, the operator set it to 5 in the PRESET ADJUST menu with the monitor's buttons. `62 01` still reported 0. Brightness had shown the same difference on December 16. The other parameters weren't tried. [Range capture](../../research/captures/pvm_picture_range_test_20261224_201319.json) · [Research notes](pvm-1953md-research.md#local-state-and-serial-state)

After someone has used the menu:

- A reading can be wrong, and nothing in it says so.
- A step starts from the register, not from the number in the menu. In the brightness test the menu went from 0 to 16 on a step of +1. With volume, such a jump can be loud.
- A setter sends nothing when the register already holds its target, even if the menu shows another number.

## Relative writes and absolute targets

`47 SELECTOR HIGH LOW` uses the observed encoding `(delta * 16) & 0x0FFF`. The word is sent most significant byte first.

| Integer delta | Encoded bytes | Physical coverage |
| --- | --- | --- |
| +1 | `00 10` | All six parameters. Repeatedly for volume, brightness and contrast |
| −1 | `0F F0` | All six parameters. Repeatedly for brightness and contrast |
| +20 | `01 40` | Brightness, restoring −20 to 0 |
| −20 | `0E C0` | Brightness, taking 0 to −20 |

The manual for the related [M2MD family](m2md.md) puts an 8-bit value in bits 11 to 4 of each preset word (p. 9). That would explain the step of `0010`, but it wasn't tested here.

The driver reads the starting word before writing, checks both endpoints against the write policy, and verifies every relative step by querying the selected register. For brightness it limits each delta to ±20 and routes sign changes through neutral. Steps of 20 were tried only between 0 and −20. Other controls use ±1, so a distant target takes many writes. A target already reported by the monitor requires no write. ACK loss is followed by readback, with no automatic repeat of the write.

The relative research recorded an ambiguous early fractional-looking attempt. Fractional precision is **Unresolved**. Brightness also had a serial value well outside the release's write envelope after that experiment. The API keeps such readings and refuses automated moves from them. Use the [research notes](pvm-1953md-research.md) and [evidence index](../../research/evidence-index.md) for the capture sequence.

## Direct absolute hardware command

The PVM-14M2MDU reference describes `41` as preset data setting, with `01` as its first data byte. The PVM-1953MD behavior is **Unresolved**. [Sony related-model interface manual, printed page 9](https://consolemods.org/wiki/images/2/20/PVM-14M2MDU.11E.pdf#page=9)

| Payload tried | Result |
| --- | --- |
| `41 01 04 07 80` | NAK with `01` |
| `41 04 07 F0` | ACK, no observed change |
| `41 04 08 00` | ACK, serial and on-screen brightness remained at +1 |

The two ACKs show apparent recognition. In the last run a verified relative −1 restored zero. The production driver uses the read–adjust–verify path. [First absolute attempt](../../research/captures/pvm_brightness_test_20261216_143118.json) · [ACK at neutral](../../research/captures/pvm_absolute_brightness_test_20261216_151514.json) · [ACK at +1](../../research/captures/pvm_absolute_zero_test_20261216_151709.json)
