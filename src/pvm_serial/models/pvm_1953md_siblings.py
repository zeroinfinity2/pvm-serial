"""Sony PVM-1353MD and PVM-2053MD. Assumed from a similar model, untested.

Everything here is the PVM-1953MD's declaration. Sony's operating instructions cover the
PVM-1353MD with it, and Sony's service manual the PVM-2053MD, whose inputs and RS-232C
connector it lists as the same (p. 1-4). Sony made a programmer's manual for these
monitors, but nobody has found a copy, and nobody has tried this on either one.
"""

from ..declaration import assumed_from
from .pvm_1953md import MODEL, PVM1953MD

REASON = "Assumed from the PVM-1953MD. No programmer's manual was found, and nobody has tried it."


class PVM1353MD(PVM1953MD):
    """Sony PVM-1353MD. Assumed from a similar model, untested."""

    model = assumed_from(MODEL, "PVM-1353MD", REASON)


class PVM2053MD(PVM1953MD):
    """Sony PVM-2053MD. Assumed from a similar model, untested."""

    model = assumed_from(MODEL, "PVM-2053MD", REASON)
