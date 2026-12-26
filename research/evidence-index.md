# PVM-1953MD evidence index

This index covers the PVM-1953MD only. Classification describes each claim, with physical verification scoped to the original test conditions.

| Label | Meaning |
| --- | --- |
| Hardware verified | A result was observed independently on the physical monitor, such as an on-screen value, input change or indicator |
| Serial readback verified | A valid protocol response or value change was captured over the serial connection |
| Partially verified | Captures establish part of the behavior, with relevant cases still untested |
| Documented on a related model | A Sony manual describes the behavior for another model |
| Inferred | An interpretation or software policy is derived from the observed evidence |
| Experimental | A probe was attempted with incomplete verification or ambiguous results |
| Unresolved | Available evidence leaves the interpretation or behavior open |

| Claim | Classification | Evidence and boundary |
| --- | --- | --- |
| 9600 8E1, RTS asserted, flow controls off | Hardware verified | [Passive capture settings](captures/pvm_passive_geometry_capture_20261216_152138.json), [active geometry script](experiments/pvm_geometry_probe.py) and captured inquiry traffic. The operator supplied the FT232R adapter model. |
| Request and response addresses, length and checksum | Serial readback verified | [Switch run](captures/pvm_switch_test_20261212_215802.json) contains matched TX/RX and ACK packets. |
| NAK code `01` and isolated code `00` | Serial readback verified | [Absolute payload NAK](captures/pvm_brightness_test_20261216_143118.json) and [extended-status NAK](captures/pvm_picture_controls_test_20261216_150709.json). Meaning of error `00` remains unresolved. |
| Four `21 80 xx 00` selections | Hardware verified | [Control run](captures/pvm_control_test_20261212_215407.json) pairs each selection with operator confirmation. |
| `60 01` input byte offset 1 and 15-byte data block | Serial readback verified | [Control run](captures/pvm_control_test_20261212_215407.json), before and after each write. |
| Front-panel and mini-DIN input synchronization | Unresolved | [December 12 state run](captures/pvm_state_test_20261212_215048.json) and [LOCAL state run](captures/pvm_state_test_20261216_140736.json). Physical entries in the LOCAL run are blank. |
| Tally, overscan, underscan enable and disable | Hardware verified | [Switch run](captures/pvm_switch_test_20261212_215802.json) includes operator confirmations for each toggle. |
| Switch flags `08`, `04`, `02` | Serial readback verified | [Switch run](captures/pvm_switch_test_20261212_215802.json) captures the individual masks. |
| Combined scan flags and mutual exclusion | Unresolved | The [switch run](captures/pvm_switch_test_20261212_215802.json) exercises the toggles individually. Production software explicitly verifies the opposing flag is cleared. |
| Remote code `12` and LOCAL `22` | Hardware verified | [REMOTE & LOCAL setup and responses](captures/pvm_geometry_probe_20261216_135224.json) and [LOCAL setup and responses](captures/pvm_geometry_probe_20261216_135902.json). Other code meanings remain open. |
| RGB A signal and sync fields | Hardware verified | [Signal test](captures/pvm_rgb_type_test_20261216_142922.json) and [sync test](captures/pvm_rgb_write_test_20261216_141706.json) capture `65`, `69`, `6A` and OSD observations. |
| RGB B signal and sync bits | Partially verified | [RGB probe](captures/pvm_rgb_config_probe_20261216_141050.json) and [signal test](captures/pvm_rgb_type_test_20261216_142922.json) preserve observed baseline RGB/external. Independent B transitions are untested. |
| Neutral `62 01` block, offsets and words | Serial readback verified | [Final picture controls data](captures/pvm_picture_controls_test_20261216_150709.json), [volume restoration](captures/pvm_volume_restore_20261216_151323.json) and [brightness large steps](captures/pvm_brightness_large_step_test_20261216_150144.json). |
| Brightness +1 and −1, OSD and word delta | Hardware verified | [Step up](captures/pvm_brightness_step_test_20261216_145336.json), [step down](captures/pvm_brightness_negative_test_20261216_145626.json) and [zero-test setup and restoration](captures/pvm_absolute_zero_test_20261216_151709.json). |
| Brightness ±20 encodings | Hardware verified | [Large brightness steps](captures/pvm_brightness_large_step_test_20261216_150144.json), from 0 to −20 and back. |
| Chroma, phase, aperture and contrast ±1 | Hardware verified | [Contrast discovery](captures/pvm_contrast_test_20261216_150428.json) and [picture controls run](captures/pvm_picture_controls_test_20261216_150709.json). Contrast initially moved when the script expected aperture, then was confirmed and restored. |
| Volume ±1 | Hardware verified | [ACK for +1](captures/pvm_picture_controls_test_20261216_150709.json), then [OSD and serial +1 followed by −1 and restoration to 0](captures/pvm_volume_restore_20261216_151323.json). |
| Volume 0 to 10, brightness 0 to 39, contrast −20 to 30, in steps of 1 | Hardware verified | [Range run](captures/pvm_picture_range_test_20261224_201319.json) of December 24, 2026. Each value was read back and seen in the PRESET ADJUST menu. The capture holds register words, not packets. |
| Steps across 0 and of up to +30 and −50 for contrast, +39 and −59 for brightness. Steps of up to +5 and −7 for volume | Hardware verified | [Jump run](captures/pvm_picture_jump_test_20261224_203144.json) of December 24, 2026. Each value was read back and seen in the PRESET ADJUST menu. The capture holds register words, not packets. |
| Volume and aperture 0 to 255, brightness −127 to 127, and contrast, chroma and phase −128 to 127, in steps of up to 127 | Hardware verified | [Full range run](captures/pvm_picture_full_range_test_20261224_205519.json) of December 24, 2026. Volume 1, 127, 128, 254 and 255, brightness −127, −1, 0 and 127, contrast, chroma and phase −128, −127, −1, 0 and 127, and aperture 0, 127, 128, 200 and 255 were read back and seen in the PRESET ADJUST menu. A second phase run was stopped at 127, read back and not confirmed in the menu. The values between them are inferred, beyond those in the range run. Chroma and phase weren't taken across 0 in one step. |
| The menu offers −128 to 127, and 0 to 255 for volume and aperture | Hardware verified | [Operator's note](captures/pvm_picture_full_range_test_20261224_205519.json). Brightness −128 wasn't sent over serial. |
| A step is added to the register, not to the menu's number | Partially verified | [Operator's note](captures/pvm_picture_full_range_test_20261224_205519.json): menu 4, register 0, a volume step of +1 gave 1. The brightness test of December 16 agrees. |
| Volume changed with the monitor's own buttons isn't reported | Hardware verified | [Range run](captures/pvm_picture_range_test_20261224_201319.json), `menu_change`: the menu went from 0 to 5 and back, and `62 01` stayed at 0. |
| Integer encoding formula and write envelope | Inferred | Tested encodings support the integer formula at every size that was tried, from −127 to +127. Other sizes are inferred. The [full range and fractional limits](../docs/models/pvm-1953md-picture.md) require further experiments. |
| `41` sets preset values on a related model | Documented on a related model | [PVM-14M2MDU interface manual, printed page 9](https://consolemods.org/wiki/images/2/20/PVM-14M2MDU.11E.pdf#page=9). |
| `41` on the PVM-1953MD | Unresolved | [NAK](captures/pvm_brightness_test_20261216_143118.json), [ACK with no change at 0](captures/pvm_absolute_brightness_test_20261216_151514.json) and [ACK with no change at +1](captures/pvm_absolute_zero_test_20261216_151709.json). |
| Local brightness and serial brightness can diverge | Partially verified | [Serial recheck](captures/pvm_brightness_recheck_20261216_145133.json) and [subsequent +1](captures/pvm_brightness_step_test_20261216_145336.json). Internal firmware architecture remains unresolved. |
| Additional inquiries | Experimental | [Original probe](captures/pvm_probe_20261212_213238.json) and [geometry run](captures/pvm_geometry_probe_20261216_135224.json) preserve raw bytes. See the [inquiry table](../docs/models/pvm-1953md.md#experimental-inquiries). |
| Geometry lookup and passive output | Unresolved | [REMOTE & LOCAL](captures/pvm_geometry_probe_20261216_135224.json), [LOCAL](captures/pvm_geometry_probe_20261216_135902.json), [completed passive trial](captures/pvm_passive_geometry_capture_20261216_152138.json) and [incomplete passive trial](captures/pvm_passive_geometry_capture_20261216_152056.json). No correlated reply change in the tested inquiries and no observed spontaneous bytes. |

All capture families requested for this release are represented. The archive contains an initial `pvm_probe_20261212_213238.json` capture, with no corresponding standalone `pvm_probe.py` available. The original model-specific programmer's manual is also missing. Contributions of either would improve reproducibility.
