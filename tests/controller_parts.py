"""Replaces a name the controller uses in every part of it (controller.py, controller_*.py)."""

from __future__ import annotations

import importlib
import pkgutil

import pytest

import device_proxy

PARTS = [
    importlib.import_module(f"device_proxy.{m.name}")
    for m in pkgutil.iter_modules(device_proxy.__path__)
    if m.name == "controller" or m.name.startswith("controller_")
]


def patch(monkeypatch: pytest.MonkeyPatch, name: str, value: object) -> None:
    found = [part for part in PARTS if hasattr(part, name)]
    assert found, f"no part of the controller has {name}"
    for part in found:
        monkeypatch.setattr(part, name, value)
