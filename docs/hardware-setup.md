# Hardware setup

**Dangerous voltage is present inside this CRT.** Keep the cabinet closed and refer internal servicing to qualified personnel. External RS-232 control uses the rear connector. These steps describe the PVM-1953MD. The [other models](#other-models) follow below. [Sony PVM-1953MD operating instructions](https://www.ifixit.com/Document/TND5KRBChBdWC6tS/Sony%20Trinitron%20Color%20Video%20Monitor%20Operators%20Manual_EN_FR_SP.pdf)

1. Use a USB adapter with RS-232 voltage levels. The maintainer's PVM-1953MD works with a Sabrent CB-FTDI, a USB adapter with an FTDI chip and a male 9-pin plug. Bare TTL UART adapters use incompatible levels.
2. Use the rear 9-pin D-sub labeled **RS-232C**. The separate 8-pin mini-DIN is **REMOTE 1**. On the PVM-1953MD that adapter plugs straight in, with no null modem adapter or crossed cable. Another adapter may be wired differently: see [the pins](#the-pins). [Sony PVM-1953MD service manual, printed page 2](https://markfixesstuff.com/wp-content/uploads/2026/10/Sony-PVM-1953MD-2053MD-Service-Manual.pdf#page=3)
3. Set the monitor to **REMOTE & LOCAL** for the initial test. Sony's operating documentation also describes **REMOTE ONLY** and **REMOTE OFF**. The captured status code `22` is labeled LOCAL by the operator and has confirmed inquiry replies. Its relationship to all documented menu modes remains unresolved. [Sony PVM-1953MD service manual, menu instructions](https://markfixesstuff.com/wp-content/uploads/2026/10/Sony-PVM-1953MD-2053MD-Service-Manual.pdf#page=14)
4. Identify the host port and pass it with `--port`. Run `python -m serial.tools.list_ports` to list ports. Example names include `/dev/ttyUSB0` on Linux, `/dev/cu.usbserial-…` on macOS, and `COM3` on Windows.
5. Start with a read-only `pvm-serial --model PVM-1953MD --port <port> status`. If the connection times out, check the selected port, permissions, cable wiring, remote menu and any other program holding the port. Add `--verbose` before `status` to see transmitted and received packets.

| Serial option | Verified on the PVM-1953MD |
| --- | --- |
| Baud | 9600 |
| Data bits | 8 |
| Parity | Even |
| Stop bits | 1 |
| RTS/CTS flow control | Disabled |
| XON/XOFF flow control | Disabled |
| DSR/DTR flow control | Disabled |
| Host RTS line | Asserted by the library |

## The pins

Sony's table for the PVM-1953MD's RS-232C connector has RX on pin 2, TX on 3, GND on 5, RTS on 7 and CTS on 8. Pins 1, 4, 6 and 9 are not used.

**Sony's names are probably those of the computer's side.** Most USB adapters with a male 9-pin plug receive on pin 2 and send on pin 3. If the names were the monitor's own, such an adapter would need a crossed cable, and the one above works without. This is worked out and not measured: that adapter's maker gives no pin table, but it also works on another device that is documented to receive on pin 3.

If nothing answers, find the pin that the adapter sends on: with the adapter plugged into a computer and nothing on its 9-pin plug, that pin has a steady negative voltage against pin 5.

## Other models

Nobody has tried these connections. The page numbers are those of [Sony's manuals](compatibility.md#sources).

| | M2MD family | PVM-20M7MDE |
| --- | --- | --- |
| Serial settings | 9600 baud, 8E1, p. 2 | 9600 baud, 8E1, p. 3 |
| Pins of the monitor's 9-pin connector, as Sony names them | 2 RX, 3 TX, 5 ground, 7 RTS, 8 CTS, p. 4 | 2 RX, 3 TX, 5 ground, 9 a tally input, p. 3 |
| Menu setting | Remote | REMOTE or REMOTE & LOCAL. It leaves the factory in LOCAL, p. 4 |

Try a straight connection first, as on the PVM-1953MD: Sony names pins 2 and 3 the same way there. Nobody has confirmed it on these models. On the PVM-20M7MDE, connect pins 2, 3 and 5 only.

The library asserts RTS and ignores CTS on every model, as on the PVM-1953MD. The M2MD manual lists both pins without saying what they must do.

Keep the adapter's other pins off pin 9 of the PVM-20M7MDE, because it is the tally input there.
