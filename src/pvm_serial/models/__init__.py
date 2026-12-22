"""The built-in models. Every pvm_*.py file here is found by itself.

`from pvm_serial.models import PVM1953MD` works for each model's name without its hyphens.
Type checkers see the class when it is imported from its own module.
"""

from importlib import import_module
from pkgutil import iter_modules

from ..monitor import Monitor

BUILT_IN: dict[str, type[Monitor]] = {}

for _found in iter_modules(__path__):
    _module = import_module(f"{__name__}.{_found.name}")
    for _value in list(vars(_module).values()):
        if isinstance(_value, type) and issubclass(_value, Monitor) and _value.__module__ == _module.__name__:
            for _name in _value.model.names:
                if _name in BUILT_IN:
                    raise RuntimeError(f"Two built-in modules declare {_name}")
                BUILT_IN[_name] = globals()[_name.replace("-", "")] = _value

__all__ = [_name.replace("-", "") for _name in BUILT_IN]
