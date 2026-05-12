"""Integration tests against real freecadcmd. Skipped if FreeCAD isn't installed."""

from __future__ import annotations

import json

import pytest

from freecad_headless_mcp.runner import (
    FreeCADNotFound,
    _truncate,
    exec_script,
    export,
    inspect,
    resolve_freecadcmd,
)

try:
    resolve_freecadcmd()
    HAS_FREECAD = True
except FreeCADNotFound:
    HAS_FREECAD = False


needs_freecad = pytest.mark.skipif(
    not HAS_FREECAD, reason="freecadcmd not installed"
)


def test_truncate_under_cap():
    assert _truncate("hello", 100) == "hello"


def test_truncate_over_cap():
    out = _truncate("x" * 1000, 50)
    assert len(out) <= 50
    assert "truncated" in out


@needs_freecad
def test_trivial_script_runs():
    result = exec_script("print('hello-from-freecad')")
    assert result.exit_code == 0, result.stderr
    assert not result.timed_out
    assert "hello-from-freecad" in result.stdout


@needs_freecad
def test_create_box_and_save_fcstd(tmp_path):
    out_fcstd = tmp_path / "box.FCStd"
    script = f"""
import FreeCAD
import Part

doc = FreeCAD.newDocument("box_doc")
box = doc.addObject("Part::Box", "Box")
box.Length = 10
box.Width = 20
box.Height = 30
doc.recompute()
doc.saveAs({str(out_fcstd)!r})
print("SAVED")
"""
    result = exec_script(script)
    assert result.exit_code == 0, result.stderr
    assert "SAVED" in result.stdout
    assert out_fcstd.is_file()
    assert out_fcstd.stat().st_size > 0


@needs_freecad
def test_export_step(tmp_path):
    fcstd = tmp_path / "box.FCStd"
    step = tmp_path / "box.step"
    exec_script(
        f"""
import FreeCAD
doc = FreeCAD.newDocument("d")
b = doc.addObject("Part::Box", "Box")
b.Length, b.Width, b.Height = 5, 5, 5
doc.recompute()
doc.saveAs({str(fcstd)!r})
"""
    )
    result = export(str(fcstd), str(step), "STEP")
    assert result.exit_code == 0, result.stderr
    assert step.is_file()
    assert step.stat().st_size > 0


@needs_freecad
def test_inspect_returns_json(tmp_path):
    fcstd = tmp_path / "box.FCStd"
    exec_script(
        f"""
import FreeCAD
doc = FreeCAD.newDocument("d")
b = doc.addObject("Part::Box", "Box")
b.Length, b.Width, b.Height = 1, 2, 3
doc.recompute()
doc.saveAs({str(fcstd)!r})
"""
    )
    result = inspect(str(fcstd))
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    begin = out.index("INSPECT_JSON_BEGIN")
    end = out.index("INSPECT_JSON_END")
    payload = out[begin:end].split("\n", 1)[1]
    report = json.loads(payload)
    assert report["object_count"] >= 1
    names = {o["name"] for o in report["objects"]}
    assert "Box" in names


@needs_freecad
def test_timeout_is_caught():
    result = exec_script(
        "import time\nwhile True:\n    time.sleep(1)\n",
        timeout_s=2,
    )
    assert result.timed_out is True
    assert result.exit_code != 0
