import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pvm_serial
from example_model import PVMEXAMPLE
from pvm_serial import ModelLoadError, UnknownModel, registry
from pvm_serial.models import BUILT_IN, PVM1953MD, PVM14M2MDU, PVM20M2MDA, PVM20M7MDE

STATUS = {
    "PVM-1353MD": "Assumed from a similar model, untested", "PVM-14M2MDA": "From Sony's manual, untested",
    "PVM-14M2MDE": "From Sony's manual, untested", "PVM-14M2MDU": "From Sony's manual, untested",
    "PVM-1953MD": "Verified on hardware", "PVM-2053MD": "Assumed from a similar model, untested",
    "PVM-20M2MDA": "From Sony's manual, untested", "PVM-20M2MDE": "From Sony's manual, untested",
    "PVM-20M2MDU": "From Sony's manual, untested", "PVM-20M7MDE": "From Sony's manual, untested",
}


def entry(name, found, package="other-package"):
    def load():
        if isinstance(found, Exception):
            raise found
        return found
    return SimpleNamespace(name=name, value="other:thing", dist=SimpleNamespace(name=package), load=load)


def installed(*entries):
    return patch.object(registry, "entry_points", lambda group: entries if group == "pvm_serial.models" else ())


class RegistryTests(unittest.TestCase):
    def test_built_in_models(self):
        with installed():
            self.assertEqual({known.name: known.status for known in pvm_serial.known_models()}, STATUS)
            for name, found in BUILT_IN.items():
                self.assertIs(pvm_serial.model(name), found)
        self.assertIs(PVM14M2MDU, PVM20M2MDA)
        self.assertIsNot(PVM1953MD, PVM20M7MDE)

    def test_names(self):
        for name in ("PVM-1953MD", "pvm-1953md", "Sony PVM 1953MD", "PVM1953MD"):
            self.assertIs(pvm_serial.model(name), PVM1953MD)
        for name in ("PVM-1954Q", "PVM-20M2MD", "PVM", ""):
            with self.assertRaisesRegex(UnknownModel, "PVM-1953MD"):
                pvm_serial.model(name)

    def test_a_model_from_another_package(self):
        with installed(entry("PVM-EXAMPLE", PVMEXAMPLE)):
            self.assertIs(pvm_serial.model("pvm-example"), PVMEXAMPLE)
            known = {found.name: found for found in pvm_serial.known_models()}["PVM-EXAMPLE"]
            self.assertEqual((known.package, known.status), ("other-package", None))
            self.assertIs(known.load(), PVMEXAMPLE)

    def test_a_package_that_fails_is_named_and_harms_nothing_else(self):
        broken = entry("PVM-EXAMPLE", ImportError("no module"))
        with installed(broken):
            self.assertEqual(len(pvm_serial.known_models()), len(BUILT_IN) + 1)
            self.assertIs(pvm_serial.model("PVM-1953MD"), PVM1953MD)
            with self.assertRaisesRegex(ModelLoadError, "other-package failed to load: ImportError: no module"):
                pvm_serial.model("PVM-EXAMPLE")
        for name, found, message in (
            ("PVM-EXAMPLE", object, "not a Monitor class"), ("PVM-OTHER", PVMEXAMPLE, "declares other names"),
        ):
            with installed(entry(name, found)), self.assertRaisesRegex(ModelLoadError, message):
                pvm_serial.model(name)

    def test_a_package_cannot_replace_a_built_in_name_or_share_one(self):
        with installed(entry("PVM-1953MD", PVMEXAMPLE)):
            self.assertIs(pvm_serial.model("PVM-1953MD"), PVM1953MD)
            with self.assertRaisesRegex(ModelLoadError, "ignored"):
                pvm_serial.known_models()[-1].load()
        with installed(entry("PVM-EXAMPLE", PVMEXAMPLE, "first"), entry("PVM-EXAMPLE", PVMEXAMPLE, "second")):
            with self.assertRaisesRegex(ModelLoadError, "first, second"):
                pvm_serial.model("PVM-EXAMPLE")

    def test_the_core_names_no_model_module(self):
        root = Path(pvm_serial.__file__).parent
        for name in ("protocol", "transport", "monitor", "declaration", "types", "common", "registry", "cli"):
            self.assertNotIn("models.pvm_", (root / f"{name}.py").read_text(encoding="utf-8"))

    def test_the_documentation_matches(self):
        root = Path(__file__).resolve().parents[1]
        example = (root / "tests/example_model.py").read_text(encoding="utf-8").strip()
        self.assertIn(f"```python\n{example}\n```", (root / "docs/adding-a-model.md").read_text(encoding="utf-8"))
        rows = [row for row in (root / "README.md").read_text(encoding="utf-8").splitlines() if row.startswith("| PVM-")]
        listed = {name.strip(): row.split("**")[1] for row in rows for name in row.split("|")[1].split(",")}
        self.assertEqual(listed, STATUS)


if __name__ == "__main__":
    unittest.main()
