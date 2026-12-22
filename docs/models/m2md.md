# PVM-14M2MD and PVM-20M2MD

**From Sony's manual, untested.** This covers the PVM-14M2MDU, PVM-14M2MDE, PVM-14M2MDA, PVM-20M2MDU, PVM-20M2MDE and PVM-20M2MDA. They share one manual and one declaration.

The source is Sony's *Interface Manual for Programmers*, 3-861-699-11(1). [Copy at ConsoleMods](https://consolemods.org/wiki/images/2/20/PVM-14M2MDU.11E.pdf). Page numbers below are its printed ones. Every write needs `allow_unverified` with the operation's name.

## Operations

| Operation | Name to allow | Request | Page |
| --- | --- | --- | --- |
| Input: LINE A, LINE B, RGB A, RGB B, SPLIT | `input` | `21 80 xx 00`, with `00`, `20`, `40`, `60`, `80` | 6 |
| Tally | `tally` | `29 35` on, `2A 35` off | 7 |
| Overscan, underscan | `scan` | `29`/`2A` with `36`, `33` | 7 |
| RGB byte | `rgb` | `2F xx` | 8 |
| Presets, 0 to 255 | `picture` | `41 01 ITEM HIGH LOW` | 9 |
| Preset change | `preset_adjust` | `47 ITEM 00 CHANGE` | 10-11 |
| Sub controls, 0 to 100 | `sub_control` | `4C ITEM VALUE` | 11 |
| V hold, 0 to 255 | `v_hold` | `4D VALUE` | 11 |
| White balance, 0 to 1023 | `white_balance` | `40 RANGE ITEM HIGH LOW` | 8-9 |
| Degauss | `degauss` | `29 31` | 7 |
| Save to nonvolatile memory | `save` | `45 02 ...` | 10 |
| Factory reset | `reset` | `4E 1F 77 9F 17` | 11-12 |

Safe mode also refuses white balance, degauss, save and reset.

**Save overwrites what the monitor keeps when it is switched off. Factory reset replaces the stored calibration and settings, and the old values are lost.** The manual asks for a wait of about ten seconds after each. The monitor object sends nothing during that time, so your next call takes longer. After a save or reset on the command line, wait yourself.

The presets are the monitor's own chroma, phase, brightness, aperture, contrast and volume. The monitor loses the new values when it goes from remote to local, unless they are saved. It ignores its front panel controls while it is controlled over the serial port (p. 9). The sub controls are a second, separate set for brightness, chroma, phase and contrast.

The manual gives no range for the presets and V hold. The limits here are what their bits can hold.

White balance changes one item of the monitor's volatile memory, in the color temperature range that the monitor reports. The library doesn't switch the range.

## Where the manual is unclear

| Point | Used here | The other reading | Effect |
| --- | --- | --- | --- |
| Order of the presets in the reply to `62 01` | Aperture, then contrast, as the bits on p. 9 | Contrast, then aperture, as the list on p. 14 | The read is `unknown`. So are writes of aperture and contrast. If the other reading is right, they fail with `VerificationError` |
| Remote status inquiry `6E` | No data, as p. 13 | One data byte, as the table on p. 5. The manual doesn't say which | The read is `unknown` |
| Step size of preset change `47` | The second byte is a signed change, and the first is `00`, as p. 11 | The change uses the same bits as the preset value on p. 9, where one step is `10` | The write is `unknown`, and the library doesn't confirm it. Read the presets afterwards |
| Factory reset of single groups `4E` | One command that resets every group | Bytes for the groups that aren't reset are sent as zero, or left out. P. 11-12 allow both | Resetting one group isn't offered, because this changes stored data |
| White balance values in the reply `71` | The same bits as in the command, p. 9 | P. 14 gives only the byte order | Confirmed only by the readback |

The PVM-1953MD sends aperture before contrast, takes `6E` without data, and uses `10` for one step. That is a hint, not evidence for these models. The PVM-1953MD also sends 15 data bytes for `60 01`, where this manual describes 3. If an M2MD monitor does the same, `get_input()` raises `UnexpectedResponse` with the packet. Please [report it](../testing-a-model.md).

## Not offered

The manual also describes the component and NTSC setup (`28`), the display language (`2B`), the menu's trap filter and chroma setup (`2C`), captions (`2E`), the split phase (`51`), the preset color temperature (part of `21`), and switching between remote and local (`30`).
