# Contributing

You can help in three ways:

- [Test a model](docs/testing-a-model.md) and report what happened. A failure is useful too.
- [Add a model](docs/adding-a-model.md).
- [Report a bug](https://github.com/zeroinfinity2/pvm-serial/issues/new?template=bug.yml).

## Set up

Use Python 3.11 or later in its own environment.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python -m pip install build twine
python -m build
python -m twine check dist/*
```

The tests need no serial port and no monitor.

`tests/golden_0_1_0.json` and `tests/golden_cli_0_1_0.json` hold the PVM-1953MD's behavior in version 0.1.0, recorded from that version. Don't edit them to make a test pass. The picture limits have been widened since, so those tests put 0.1.0's limits back first.

## Evidence

- Say where each command comes from: a capture, or a document's number and page. Never raise an operation's evidence because a similar model works that way.
- For a hardware test, record the exact model, adapter, cable, serial settings, remote mode, input, signal, the bytes before and after, what you saw, and whether you could set it back. Change one thing at a time. Keep failed and unclear runs too.
- Remove machine paths, port names, serial numbers and names of people.
- Link PVM-1953MD captures in the [evidence index](research/evidence-index.md).
- Don't add Sony's documents, pictures of them, or their text.

The scripts in `research/` are old experiments. Read one before you run it with a monitor connected, and see the [hardware safety guidance](docs/hardware-setup.md).
