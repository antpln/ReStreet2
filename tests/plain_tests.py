"""Test files written as plain functions (def test_x(tmp_path): assert ...): unittest finds only classes, and silently ran none of them.

At the end of such a file: `Functions = plain_tests.case(globals())`.
"""
import inspect
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def case(module: dict) -> type:
    """A TestCase with every test_ function of the module. They may ask for tmp_path (an empty folder) and patch (mock.patch.object)."""
    def method(function):
        wants = inspect.signature(function).parameters

        def run(self):
            given = {}
            if "tmp_path" in wants:
                tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
                given["tmp_path"] = Path(tmp.name)
            if "patch" in wants:
                def patch(*args):
                    p = mock.patch.object(*args); p.start(); self.addCleanup(p.stop)
                given["patch"] = patch
            function(**given)
        run.__doc__ = function.__doc__
        return run
    tests = {name: method(f) for name, f in module.items() if name.startswith("test_") and inspect.isfunction(f)}
    return type("Functions", (unittest.TestCase,), {**tests, "__module__": module["__name__"]})
