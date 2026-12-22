# Serial protocol

All byte values here are hexadecimal. The models in this library share one frame format. Addresses, commands and data belong to each model.

## Frame

```text
Request   02 LENGTH MONITOR CONTROLLER COMMAND [DATA...] CHECKSUM
Reply     02 LENGTH CONTROLLER MONITOR COMMAND [DATA...] CHECKSUM
```

LENGTH counts the bytes from the first address to the last data byte, so it is at least 3. CHECKSUM makes the sum of all bytes from LENGTH to CHECKSUM zero modulo 256.

| | PVM-1953MD | M2MD family | PVM-20M7MDE |
| --- | --- | --- | --- |
| Monitor address | `01`, recorded | `01`, p. 3 | `02`, p. 4 |
| Controller address | `41`, recorded | `41` to `7F`, p. 3 | `41` to `7F`, p. 4 |
| Serial settings | 9600 baud, 8E1, recorded | 9600 baud, 8E1, p. 2 | 9600 baud, 8E1, p. 3 |

The library always uses the controller address `41`. Page numbers are those of [Sony's manuals](compatibility.md#sources).

## Replies

| Command | Meaning |
| --- | --- |
| `04` | ACK: the monitor accepted a write |
| `05` | NAK, with one error byte |
| The request's command plus `10` | The answer to an inquiry |

Sony's two manuals give the bits of the NAK byte the same names (M2MD p. 15, PVM-20M7MDE p. 12):

| Bit | `80` | `40` | `20` | `10` | `04` | `01` |
| --- | --- | --- | --- | --- | --- | --- |
| Meaning | Timeout | Framing | Overrun | Parity | Checksum | Undefined message |

The PVM-20M7MDE sends NAK `00` for everything except the remote status inquiry while it is in LOCAL (p. 12). The PVM-1953MD has sent `00` and `01`. What `00` means there isn't known.

Both manuals ask the controller to send one message at a time, to leave less than 10 ms between bytes, and to wait more than 10 ms after a NAK. The library waits 20 ms after a NAK from those models.

## Recorded packets

From the PVM-1953MD:

| Meaning | Direction | Bytes |
| --- | --- | --- |
| Remote status inquiry | Sent | `02 03 01 41 6E 4D` |
| Remote status `12` | Received | `02 04 41 01 7E 12 2A` |
| ACK | Received | `02 03 41 01 04 B7` |
| NAK `01` | Received | `02 04 41 01 05 01 B4` |
| NAK `00` | Received | `02 04 41 01 05 00 B5` |

They come from the [switch test](../research/captures/pvm_switch_test_20261212_215802.json), the [brightness test](../research/captures/pvm_brightness_test_20261216_143118.json) and the [picture controls test](../research/captures/pvm_picture_controls_test_20261216_150709.json).

## What the library checks

The library checks the length, checksum, addresses, reply command and data shape of every reply. It accepts frames in pieces, and skips noise and wrong frames until the reply timeout. A byte `02` can occur inside a frame, so the reader relies on the length and checksum.

ACK and NAK don't say which request they answer. Use one controller for each port. A late reply to an earlier, identical inquiry can't be told from a new one.
