"""Smoke test: the package and its five modules import."""

import importlib

import pytest

MODULES = ["tasksets", "generation", "judging", "analysis", "runs"]


def test_package_imports() -> None:
    """The top-level package imports."""
    importlib.import_module("eval_skeleton")


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name: str) -> None:
    """Each module imports through its public package."""
    importlib.import_module(f"eval_skeleton.modules.{name}")
