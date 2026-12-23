"""Test files written as plain functions (def test_x(tmp_path)), for ./restreet test: unittest only collects TestCase classes, so without
this such a file passes by never running. In the file: load_tests = plain_functions.loader(globals())"""
import inspect
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class Patch:
    """The one call of pytest's monkeypatch these files use."""
    def __init__(self, case): self.case = case

    def setattr(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start(); self.case.addCleanup(p.stop)


def loader(module):
    def case(name, function):
        class Plain(unittest.TestCase):
            def runTest(self):
                needs, given = inspect.signature(function).parameters, {}
                if "tmp_path" in needs:
                    folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
                    given["tmp_path"] = Path(folder.name)
                if "monkeypatch" in needs: given["monkeypatch"] = Patch(self)
                function(**given)

            def id(self): return f"{module['__name__']}.{name}"
            __str__ = id
        return Plain()

    def load_tests(_loader, standard, _pattern):
        standard.addTests(case(n, f) for n, f in list(module.items()) if n.startswith("test_") and inspect.isfunction(f))
        return standard
    return load_tests
