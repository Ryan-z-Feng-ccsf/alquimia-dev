"""Atomic artifact writes by utils.artifacts."""

import json
import math

import pytest

from mcp_alquimia.utils.artifacts import write_json, write_text


def test_write_text_replaces_the_file_and_leaves_no_temporary(tmp_path):
    """An existing file is replaced whole and the temporary file is gone."""
    path = tmp_path / "system.in"
    path.write_text("old")

    write_text(path, "new\n")

    assert path.read_text() == "new\n", "content replaced"
    assert [entry.name for entry in tmp_path.iterdir()] == ["system.in"], "no .tmp left"


def test_write_json_rejects_non_finite_numbers_and_keeps_the_old_file(tmp_path):
    """NaN is refused before anything replaces the existing artifact."""
    path = tmp_path / "simulation_results.json"
    write_json(path, {"pH": 7.0})

    with pytest.raises(ValueError):
        write_json(path, {"pH": math.nan})

    assert json.loads(path.read_text()) == {"pH": 7.0}, "old artifact kept"
