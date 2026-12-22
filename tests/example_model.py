"""An invented monitor, the example in docs/adding-a-model.md."""

from enum import IntEnum

from pvm_serial import Evidence, InputStatus, Model, Monitor, Read, SerialSettings, Write


class Input(IntEnum):
    COMPOSITE = 0x01
    RGB = 0x02


def input_status(data: bytes) -> InputStatus:
    known = {member.value: member for member in Input}
    return InputStatus(known.get(data[0]), data[0])


class PVMEXAMPLE(Monitor):
    """Sony PVM-EXAMPLE. From Sony's manual, untested."""

    model = Model(
        names=("PVM-EXAMPLE",),
        serial=SerialSettings(baudrate=4800, bytesize=8, parity="N", stopbits=1),
        monitor_address=0x03,
        controller_address=0x41,
        reply_offset=0x10,
        reads={"input": Read(b"\x60", input_status, Evidence.DOCUMENTED, "0-000-000-00, p. 7", length=1)},
        writes={
            "input": Write(lambda selected: bytes((0x21, selected)), Evidence.DOCUMENTED, "0-000-000-00, p. 5"),
            "erase": Write(lambda: b"\x4e", Evidence.DOCUMENTED, "0-000-000-00, p. 9", harmful=True,
                           warning="It erases the stored settings."),
        },
        inputs=Input,
    )

    def erase(self):
        """Erase the stored settings. Safe mode refuses this."""
        return self._send(self._encoder("erase")(), True)
