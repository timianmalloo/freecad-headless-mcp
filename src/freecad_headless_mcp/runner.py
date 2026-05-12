"""Subprocess wrapper for FreeCAD's headless interpreter (``freecadcmd``).

Resolves the binary path, writes user scripts to a scratch dir for the audit
trail, runs them with a hard timeout, and caps captured output to keep token
counts predictable.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

DEFAULT_FREECADCMD_MACOS = (
    "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"
)
DEFAULT_WORKDIR = "/tmp/freecad-headless-mcp"
DEFAULT_TIMEOUT_S = 60
DEFAULT_MAX_OUTPUT_BYTES = 1_048_576  # 1 MiB

_TRUNC_MARKER = "\n... [output truncated] ...\n"


@dataclass(slots=True)
class RunResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    script_path: str  # for debug — kept on disk, not auto-cleaned


class FreeCADNotFound(RuntimeError):
    pass


def resolve_freecadcmd() -> str:
    """Locate freecadcmd. Env override wins; macOS default falls back to ``which``."""
    env_path = os.environ.get("FREECADCMD_PATH")
    if env_path:
        if not Path(env_path).is_file():
            raise FreeCADNotFound(
                f"FREECADCMD_PATH={env_path!r} is set but the file does not exist"
            )
        return env_path

    if Path(DEFAULT_FREECADCMD_MACOS).is_file():
        return DEFAULT_FREECADCMD_MACOS

    which = shutil.which("freecadcmd")
    if which:
        return which

    raise FreeCADNotFound(
        "freecadcmd not found. Set FREECADCMD_PATH or install FreeCAD."
    )


def _workdir() -> Path:
    p = Path(os.environ.get("FREECAD_HEADLESS_WORKDIR", DEFAULT_WORKDIR))
    p.mkdir(parents=True, exist_ok=True)
    return p


def _max_output_bytes() -> int:
    raw = os.environ.get("FREECAD_HEADLESS_MAX_OUTPUT_BYTES")
    if not raw:
        return DEFAULT_MAX_OUTPUT_BYTES
    return int(raw)


def _truncate(text: str, cap: int) -> str:
    if len(text) <= cap:
        return text
    head = cap - len(_TRUNC_MARKER)
    if head <= 0:
        return _TRUNC_MARKER
    return text[:head] + _TRUNC_MARKER


def exec_script(script: str, timeout_s: int = DEFAULT_TIMEOUT_S) -> RunResult:
    """Write ``script`` to a temp file and run it under freecadcmd.

    The script path is preserved on disk to give a debug trail; the workdir
    is *not* auto-cleaned. Callers needing isolation should rotate workdirs.
    """
    binary = resolve_freecadcmd()
    work = _workdir()
    script_path = work / f"run-{uuid.uuid4().hex}.py"
    script_path.write_text(script, encoding="utf-8")

    env = os.environ.copy()
    # freecadcmd still negotiates a Qt platform on some builds; force offscreen.
    env.setdefault("QT_QPA_PLATFORM", "offscreen")

    timed_out = False
    try:
        proc = subprocess.run(
            [binary, str(script_path)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
            check=False,
        )
        stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or b"").decode("utf-8", errors="replace") if isinstance(
            exc.stdout, bytes
        ) else (exc.stdout or "")
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace") if isinstance(
            exc.stderr, bytes
        ) else (exc.stderr or "")
        code = -1

    cap = _max_output_bytes()
    return RunResult(
        exit_code=code,
        stdout=_truncate(stdout, cap),
        stderr=_truncate(stderr, cap),
        timed_out=timed_out,
        script_path=str(script_path),
    )


def export(input_fcstd: str, output_path: str, format: str) -> RunResult:
    """Convert an .FCStd file to STEP/STL/IGES via a generated script."""
    fmt = format.upper()
    if fmt not in {"STEP", "STL", "IGES"}:
        raise ValueError(f"Unsupported export format: {format!r}")

    in_p = Path(input_fcstd).resolve()
    out_p = Path(output_path).resolve()
    if not in_p.is_file():
        raise FileNotFoundError(f"Input FCStd not found: {in_p}")
    out_p.parent.mkdir(parents=True, exist_ok=True)

    script = _EXPORT_TEMPLATE.format(
        input_path=repr(str(in_p)),
        output_path=repr(str(out_p)),
        format=repr(fmt),
    )
    return exec_script(script)


def inspect(input_fcstd: str) -> RunResult:
    """Load an .FCStd and emit a JSON tree summary on stdout."""
    in_p = Path(input_fcstd).resolve()
    if not in_p.is_file():
        raise FileNotFoundError(f"Input FCStd not found: {in_p}")
    script = _INSPECT_TEMPLATE.format(input_path=repr(str(in_p)))
    return exec_script(script)


_EXPORT_TEMPLATE = """\
import FreeCAD
import Part
import Mesh
import Import

doc = FreeCAD.open({input_path})
fmt = {format}
out_path = {output_path}

# Collect every solid/shape we can find on the active document.
shapes = []
for obj in doc.Objects:
    if hasattr(obj, "Shape") and obj.Shape and not obj.Shape.isNull():
        shapes.append(obj)

if not shapes:
    raise RuntimeError(
        "No exportable shapes found in document {input_path}"
    )

if fmt == "STEP":
    Import.export(shapes, out_path)
elif fmt == "IGES":
    Import.export(shapes, out_path)
elif fmt == "STL":
    Mesh.export(shapes, out_path)
else:
    raise ValueError("Unsupported format: " + fmt)

print("EXPORT_OK", out_path)
"""

_INSPECT_TEMPLATE = """\
import json
import FreeCAD

doc = FreeCAD.open({input_path})
report = {{
    "name": doc.Name,
    "label": doc.Label,
    "object_count": len(doc.Objects),
    "objects": [],
}}
for obj in doc.Objects:
    entry = {{
        "name": obj.Name,
        "label": obj.Label,
        "type": obj.TypeId,
    }}
    if hasattr(obj, "Shape") and obj.Shape and not obj.Shape.isNull():
        s = obj.Shape
        bb = s.BoundBox
        entry["volume"] = s.Volume
        entry["area"] = s.Area
        entry["bbox"] = [
            bb.XMin, bb.YMin, bb.ZMin,
            bb.XMax, bb.YMax, bb.ZMax,
        ]
    report["objects"].append(entry)

print("INSPECT_JSON_BEGIN")
print(json.dumps(report, indent=2))
print("INSPECT_JSON_END")
"""
