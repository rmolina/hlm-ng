"""Smoke tests for the editable workspace and installed wheels."""

import unittest
from importlib import import_module
from importlib.resources import files


class PackageTests(unittest.TestCase):
    def test_typing_markers(self) -> None:
        for name in ("hlm_ng", "hlm_models"):
            with self.subTest(package=name):
                self.assertTrue(files(name).joinpath("py.typed").is_file())

    def test_model_modules(self) -> None:
        for name in ("hlm_models.model252", "hlm_models.model400"):
            with self.subTest(module=name):
                import_module(name)
