# PVM-1953MD

**Verified on hardware**, on one monitor. The [evidence index](../../research/evidence-index.md) links each claim to its experiment. The picture and audio registers have [their own page](pvm-1953md-picture.md), and so do the [research notes](pvm-1953md-research.md).

The payloads below leave out STX, length, addresses and checksum. A confidence label applies to the observation next to it.

This model has no commands that safe mode guards. Only what was tried here is offered. Sony's manual for the related [M2MD family](m2md.md) describes more, but nobody has tried it on a PVM-1953MD.

## Input

| Serial selection | Write payload | Inquiry code at offset 1 |
| --- | --- | --- |
| LINE A | `21 80 00 00` | `00` |
| LINE B | `21 80 20 00` | `20` |
| RGB A | `21 80 40 00` | `40` |
| RGB B | `21 80 60 00` | `60` |

**Hardware verified** for the four writes. **Serial readback verified** for `60 01` → `70` with 15 data bytes. The second data byte identifies the serial selection. Independent front-panel and mini-DIN changes are **Unresolved**. Use `62 01` for the picture registers.

## Tally and scan

| Function | Enable | Disable | Mask in FLAGS |
| --- | --- | --- | --- |
| Tally | `29 35` | `2A 35` | `08` |
| Overscan | `29 36` | `2A 36` | `04` |
| Underscan | `29 33` | `2A 33` | `02` |

**Hardware verified** individually. `6D 80` → `7D 80 FLAGS` is **Serial readback verified**. Normal scan clears both scan bits. The driver explicitly turns off the opposing scan mode, checks that it is off, then applies and verifies the requested mode. If both bits are set, the driver exposes the raw flags and reports the logical scan mode as unknown. Combined flags and independent local changes require further testing.

## Remote mode

`6E` → `7E CODE`. The operator's REMOTE & LOCAL test returned `12`. The LOCAL test returned `22`. Other codes are returned as raw integers with no mapped mode. The driver's remote status function is read-only.

The library names `12` REMOTE_AND_LOCAL, after the menu setting in that test. Sony's manuals for [related models](../compatibility.md#how-the-models-differ) read `12` as remote control over the serial port, and one of them has a separate code, `32`, for remote and local. On December 24, 2026, the operator reported that REMOTE ONLY also returns `12`. The front buttons then did nothing, but the monitor's menu still changed the picture and the volume. So `12` doesn't show that nobody can change them at the monitor.

## RGB and component configuration

`6D 10` → `7D 10 XX`. Write with `2F XX`.

| Bits | Field |
| --- | --- |
| 7–6 | RGB B signal |
| 5–4 | RGB B sync |
| 3–2 | RGB A signal |
| 1–0 | RGB A sync |

Signal `01` means RGB and `10` means component. Sync `01` means internal and `10` means external. The remaining encodings are unknown and their raw bits are retained.

| Captured byte | RGB A | RGB B |
| --- | --- | --- |
| `69` | Component/internal | RGB/external |
| `6A` | Component/external | RGB/external |
| `65` | RGB/internal | RGB/external |

**Hardware verified** transitions link RGB/internal ↔ component/internal ↔ component/external on A. The driver changes one A field per write, checks the full configuration byte, and preserves the upper nibble. RGB B fields are **Partially verified** at the captured baseline. Independent changes to RGB B and RGB/external on A are **Unresolved**.

`set_rgb_a_configuration()` does that. `set_rgb_configuration()` writes the whole byte in one step and reads it back. Only `65`, `69` and `6A` are verified. Every other byte needs `allow_unverified={"rgb"}`.

## Picture and audio

`62 01` → `72 01 <six words>`. `47 SELECTOR HIGH LOW` adjusts one parameter relatively. See [picture and audio](pvm-1953md-picture.md) for offsets, encodings and bounds.

## Experimental inquiries

These response bytes are **Serial readback verified** in the [REMOTE & LOCAL geometry run](../../research/captures/pvm_geometry_probe_20261216_135224.json). The full semantics of the blocks are **Unresolved**. `monitor.inquire()` and the command line's `diagnostic` return the raw frames.

| Request | Reply command | Observed data |
| --- | --- | --- |
| `60 03` | `70` | `01 60 00 00 00 00 00 00 00 00 00 00 00 00 00` |
| `60 FF` | `70` | `41 60 00 00 00 00 00 00 00 00 00 00 00 32 00` |
| `61 04` | `71` | `44 0A 58 0A F0 08 60 06 EC 08 00 06 28` |
| `6B` | `7B` | `32 32 32 32` |
| `6B 95` | `7B` | `32 32 32 32` |
| `6C` | `7C` | `80` |
| `6D 11` | `7D` | `11 11 69` |
| `6D FF` | `7D` | `9F 11 41 11 69 00` |

A `6D FF` inquiry once returned a valid NAK with error byte `00`. The subsequent [volume restoration](../../research/captures/pvm_volume_restore_20261216_151323.json) obtained normal replies. The cause is **Unresolved**. [NAK capture](../../research/captures/pvm_picture_controls_test_20261216_150709.json)
