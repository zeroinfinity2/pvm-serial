# PVM-20M7MDE

**From Sony's manual, untested.**

The source is Sony's *Interface Manual for Programmers*, 3-810-592-11(1). [Copy at Sony](https://pro.sony/s3/cms-static-content/operation-manual/3810592111.pdf). Page numbers below are its printed ones. Every write needs `allow_unverified` with the operation's name.

The monitor leaves the factory in LOCAL, where it can't be controlled. Set REMOTE or REMOTE & LOCAL in its on-screen menu (p. 4). In LOCAL it answers only the remote status inquiry, and refuses the rest with NAK `00` (p. 12).

## Operations

| Operation | Name to allow | Request | Page |
| --- | --- | --- | --- |
| Input: LINE A, LINE B, RGB A, RGB B | `input` | `21 80 xx 00`, with `00`, `20`, `40`, `60` | 6 |
| Normal scan, underscan | `scan` | `21 10 xx 00`, with `00`, `01` | 6 |
| Tally | `tally` | `29 35` on, `2A 35` off | 6-7 |
| RGB byte | `rgb` | `2F xx` | 7 |
| Picture: chroma, brightness, aperture, contrast, volume, 0 to 100 | `picture` | `4C ITEM VALUE` | 9 |
| White balance, 0 to 255 | `white_balance` | `40 04 ITEM VALUE` | 8 |
| Beam landing, 0 to 100 | `landing` | `4D VALUE` | 9 |
| Degauss | `degauss` | `29 31` | 6 |
| Save to nonvolatile memory | `save` | `45 04 ITEMS` | 8 |
| Factory reset | `reset` | `4E GROUPS BALANCE CONTROLS` | 9-10 |

Safe mode also refuses white balance, landing, degauss, save and reset.

**Save overwrites what the monitor keeps when it is switched off. Factory reset replaces the stored calibration and settings, and the old values are lost.**

**The monitor writes every tally change to its nonvolatile memory** (p. 6-7), and such memory wears with use. Safe mode doesn't refuse it, but don't make the tally blink. The tally pin of the RS-232C connector has priority over the command. Nothing reads the tally back, so `serially_reported` is None.

This model has no overscan and no phase control.

## Where the manual is unclear

The save command has two bits with the same label, "RAM data → USER 1" (p. 8). One of them probably means USER 2. Because this changes stored data, `save()` doesn't offer white balance. It saves only the sub controls and the landing.

The manual gives no waiting time after a save or a reset. The one for the M2MD family asks for about ten seconds.

## Not offered

The manual also describes the sync choice, AFC and preset color temperature (parts of `21`), power saving (`37`), the display language (`2B`), and switching between REMOTE and REMOTE & LOCAL (`30`).
