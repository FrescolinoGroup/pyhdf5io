"""Regression tests for entry point discovery and lazy plugin loading."""

import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fsc.hdf5_io import _save_load


class SelectableGroups:
    """Model a grouped entry point collection with group selection."""

    def __init__(self, groups):
        self.groups = groups

    def select(self, *, group):
        """Return the entry points in the requested group."""
        return self.groups.get(group, ())


@pytest.fixture(name="entrypoint_mapping")
def fixture_entrypoint_mapping(monkeypatch):
    """Isolate discovery from the cache and block the old discovery module."""
    monkeypatch.setitem(sys.modules, "pkg_resources", None)
    mapping = _save_load._get_entrypoint_mapping  # pylint: disable=protected-access
    mapping.cache_clear()
    yield mapping
    mapping.cache_clear()


@pytest.mark.parametrize("collection", [SelectableGroups, dict])
def test_entrypoint_discovery(monkeypatch, entrypoint_mapping, collection):
    """Discover the requested group and load the last matching entry point."""
    group = "fsc.hdf5_io.load"
    entry_point = SimpleNamespace(name="example.object", load=Mock())
    earlier_entry_point = SimpleNamespace(name=entry_point.name, load=Mock())
    other_entry_point = SimpleNamespace(name="other", load=Mock())
    entry_points = collection(
        {group: [earlier_entry_point, entry_point], "other.group": [other_entry_point]}
    )
    monkeypatch.setattr(
        _save_load.importlib_metadata, "entry_points", lambda: entry_points
    )

    mapping = entrypoint_mapping(group)
    assert mapping == {entry_point.name: entry_point}
    assert mapping[entry_point.name] is entry_point
    assert entrypoint_mapping("missing.group") == {}
    assert (
        _save_load._try_loading_parts(  # pylint: disable=protected-access
            identifier="example.object.Child", entry_point_mapping=mapping
        )
        == entry_point.name
    )
    entry_point.load.assert_called_once_with()
    earlier_entry_point.load.assert_not_called()
    other_entry_point.load.assert_not_called()


def test_entrypoint_mapping_cache(monkeypatch, entrypoint_mapping):
    """Reuse a group lookup until the discovery cache is cleared."""
    group = "fsc.hdf5_io.load"
    entry_point = SimpleNamespace(name="example.object")
    discover = Mock(return_value=SelectableGroups({group: [entry_point]}))
    monkeypatch.setattr(_save_load.importlib_metadata, "entry_points", discover)

    mapping = entrypoint_mapping(group)
    assert mapping == {entry_point.name: entry_point}
    assert entrypoint_mapping(group) is mapping
    discover.assert_called_once_with()

    entrypoint_mapping.cache_clear()
    assert entrypoint_mapping(group) == mapping
    assert discover.call_count == 2


def test_installed_sympy_plugins(tmp_path):
    """Discover installed save and load plugins in a fresh Python process."""
    pytest.importorskip("sympy")
    script = """
import sys

sys.modules['pkg_resources'] = None

import sympy
from fsc.hdf5_io import load, save
from fsc.hdf5_io._save_load import _get_entrypoint_mapping

assert 'sympy' in _get_entrypoint_mapping('fsc.hdf5_io.save')
assert 'sympy.object' in _get_entrypoint_mapping('fsc.hdf5_io.load')
assert 'fsc.hdf5_io._sympy_save' not in sys.modules
assert 'fsc.hdf5_io._sympy_load' not in sys.modules

obj = sympy.Symbol('x') ** 2 + 1
save(obj, 'sympy.hdf5')
assert 'fsc.hdf5_io._sympy_save' in sys.modules
assert 'fsc.hdf5_io._sympy_load' not in sys.modules
assert load('sympy.hdf5') == obj
assert 'fsc.hdf5_io._sympy_load' in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-B", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
    )
    assert result.returncode == 0, result.stderr
