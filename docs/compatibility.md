# Models, sources and differences

`pvm-serial models` lists the known models with one of these labels:

| Label | Meaning |
| --- | --- |
| Verified on hardware | Everything offered for this model was tried on a real one |
| Partly verified on hardware | Some of it was. No model has this label yet |
| From Sony's manual, untested | Sony describes it for this model. Nobody has tried it with this library |
| Assumed from a similar model, untested | There is no programmer's manual, and nobody has tried it |

Behind the label, each read and write has its own evidence, with a source: `verified`, `documented` or `unknown`. A write that isn't `verified` needs your [permission by name](../README.md#untested-commands).

```python
from pvm_serial.models import PVM20M7MDE

for name, write in PVM20M7MDE.model.writes.items():
    print(name, write.evidence, write.source)
```

## How the models differ

| | PVM-1953MD | M2MD family | PVM-20M7MDE |
| --- | --- | --- | --- |
| Monitor address | `01` | `01` | `02` |
| Inputs | LINE A, LINE B, RGB A, RGB B | The same and SPLIT | LINE A, LINE B, RGB A, RGB B |
| Scan | Normal, overscan, underscan | Normal, overscan, underscan | Normal, underscan |
| Tally readback | Yes | Yes | No |
| Picture values | Relative steps from neutral | Presets, 0 to 255. Sub controls, 0 to 100 | Sub controls, 0 to 100, without phase |
| RGB byte | The same bits on all three | | |
| Remote status `12` | Named REMOTE_AND_LOCAL here, after the menu setting in the test | Remote | Remote |
| Remote status `22` | LOCAL | Local | Local |
| Remote status `32` | Never seen | Not in the manual | Remote and local |

The PVM-1953MD's name for `12` stays as it is. Sony's manuals for the other models read the same byte as two fields: who controls the monitor, and that the remote control is serial.

A related model's manual can explain a PVM-1953MD capture, but it doesn't verify anything on the PVM-1953MD.

## PVM-1353MD and PVM-2053MD

Both use the PVM-1953MD's declaration, with every operation marked `unknown`.

- Sony's operating instructions cover the PVM-1353MD together with the PVM-1953MD.
- Sony's service manual covers the PVM-2053MD together with the PVM-1953MD. It lists the same inputs and the same kind of RS-232C connector for both (p. 1-4). The PVM-2053MD is the European model, with another chassis.

Sony packed an *Interface Manual for Programmers* with the PVM-1953MD and the PVM-2053MD (service manual, p. 2-3). We haven't found a copy. If you have one, please [open an issue](https://github.com/zeroinfinity2/pvm-serial/issues/new?template=new-model.yml).

## Sources

- Sony *Interface Manual for Programmers*, 3-861-699-11(1): PVM-14M2MDU, PVM-20M2MDU, PVM-14M2MDE, PVM-20M2MDE, PVM-14M2MDA and PVM-20M2MDA. [Copy at ConsoleMods](https://consolemods.org/wiki/images/2/20/PVM-14M2MDU.11E.pdf)
- Sony *Interface Manual for Programmers*, 3-810-592-11(1): PVM-20M7MDE. [Copy at Sony](https://pro.sony/s3/cms-static-content/operation-manual/3810592111.pdf)
- Sony *Operating Instructions* for the PVM-1353MD and PVM-1953MD. [Copy at iFixit](https://www.ifixit.com/Document/TND5KRBChBdWC6tS/Sony%20Trinitron%20Color%20Video%20Monitor%20Operators%20Manual_EN_FR_SP.pdf)
- Sony *Service Manual* for the PVM-1953MD and PVM-2053MD. [Reference](https://markfixesstuff.com/sdm_downloads/sony-pvm-1953md-2053md-service-manual/)

This repository links to Sony's documents and doesn't contain them.

## Other models

Don't use a listed model's class for a monitor with another name. The same command can mean something else there. [Test your model](testing-a-model.md) or [add it](adding-a-model.md).
