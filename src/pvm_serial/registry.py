"""Find a model by name, here or in another installed package.

Another package offers its models as entry points in the group `pvm_serial.models`. Its code is
imported only when one of its models is loaded.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points

from .exceptions import ModelLoadError, UnknownModel
from .models import BUILT_IN
from .monitor import Monitor

GROUP = "pvm_serial.models"


@dataclass(frozen=True, slots=True)
class KnownModel:
    name: str
    package: str
    status: str | None  # None until another package's model is loaded.
    load: Callable[[], type[Monitor]]


def _key(name: str) -> str:
    key = "".join(character for character in name.upper() if character.isalnum())
    return key.removeprefix("SONY")


def _package(entry: EntryPoint) -> str:
    return entry.dist.name if entry.dist is not None else entry.value


def _loader(entry: EntryPoint) -> Callable[[], type[Monitor]]:
    where = f"{entry.name} from the package {_package(entry)}"

    def load() -> type[Monitor]:
        if _key(entry.name) in map(_key, BUILT_IN):
            raise ModelLoadError(f"{where} is ignored, because pvm-serial has a model with that name")
        try:
            found = entry.load()
        except Exception as exc:  # Whatever the other package raises, name the package.
            raise ModelLoadError(f"{where} failed to load: {type(exc).__name__}: {exc}") from exc
        if not (isinstance(found, type) and issubclass(found, Monitor)):
            raise ModelLoadError(f"{where} is not a Monitor class")
        if _key(entry.name) not in map(_key, found.model.names):
            raise ModelLoadError(f"{where} declares other names: {', '.join(found.model.names)}")
        return found

    return load


def known_models() -> tuple[KnownModel, ...]:
    """Every model that can be named. This imports no other package."""
    return (
        *(KnownModel(name, "pvm-serial", found.model.status, lambda found=found: found)
          for name, found in sorted(BUILT_IN.items())),
        *(KnownModel(entry.name, _package(entry), None, _loader(entry))
          for entry in sorted(entry_points(group=GROUP), key=lambda entry: entry.name)),
    )


def model(name: str) -> type[Monitor]:
    """The class for a model's name, such as "PVM-1953MD". There is no fallback for other names."""
    matches = [known for known in known_models() if _key(known.name) == _key(name)]
    if not matches:
        raise UnknownModel(f"Unknown model {name!r}. Known models: {', '.join(k.name for k in known_models())}")
    if len(matches) > 1 and matches[0].package != "pvm-serial":
        raise ModelLoadError(f"Several packages offer {name}: {', '.join(known.package for known in matches)}")
    return matches[0].load()
