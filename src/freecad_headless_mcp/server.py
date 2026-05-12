"""Headless FreeCAD MCP server — stdio transport, three tools, no GUI."""

from __future__ import annotations

import logging

import anyio
import click
import mcp.types as types
from mcp.server.lowlevel import Server

from .runner import (
    DEFAULT_TIMEOUT_S,
    FreeCADNotFound,
    RunResult,
    exec_script,
    export,
    inspect,
    resolve_freecadcmd,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("freecad_headless_mcp.server")


TOOLS: list[types.Tool] = [
    types.Tool(
        name="freecad_exec_script",
        title="Run FreeCAD Python Script",
        description=(
            "Run an arbitrary FreeCAD Python script under freecadcmd "
            "(headless). The script has full access to the FreeCAD module. "
            "Returns stdout, stderr, exit code, and the temp script path."
        ),
        inputSchema={
            "type": "object",
            "required": ["script"],
            "properties": {
                "script": {
                    "type": "string",
                    "description": "FreeCAD Python source to execute.",
                },
                "timeout_s": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 600,
                    "default": DEFAULT_TIMEOUT_S,
                    "description": "Hard wall-clock timeout in seconds.",
                },
            },
        },
        annotations=types.ToolAnnotations(
            destructiveHint=True,
            idempotentHint=False,
            readOnlyHint=False,
        ),
    ),
    types.Tool(
        name="freecad_export",
        title="Export FCStd to STEP/STL/IGES",
        description=(
            "Open an .FCStd file headlessly and export every shape-bearing "
            "object to STEP, STL, or IGES at the given output path."
        ),
        inputSchema={
            "type": "object",
            "required": ["input_fcstd", "output_path", "format"],
            "properties": {
                "input_fcstd": {
                    "type": "string",
                    "description": "Absolute path to source .FCStd file.",
                },
                "output_path": {
                    "type": "string",
                    "description": "Absolute path for the exported file.",
                },
                "format": {
                    "type": "string",
                    "enum": ["STEP", "STL", "IGES"],
                },
            },
        },
        annotations=types.ToolAnnotations(
            destructiveHint=False,
            idempotentHint=True,
            readOnlyHint=False,
        ),
    ),
    types.Tool(
        name="freecad_inspect",
        title="Inspect FCStd Document",
        description=(
            "Open an .FCStd file headlessly and emit a JSON summary of its "
            "objects, types, volumes, areas, and bounding boxes."
        ),
        inputSchema={
            "type": "object",
            "required": ["input_fcstd"],
            "properties": {
                "input_fcstd": {
                    "type": "string",
                    "description": "Absolute path to .FCStd file.",
                },
            },
        },
        annotations=types.ToolAnnotations(
            destructiveHint=False,
            idempotentHint=True,
            readOnlyHint=True,
        ),
    ),
]

_TOOLS_BY_NAME = {t.name: t for t in TOOLS}


def _format_run(name: str, result: RunResult) -> types.CallToolResult:
    is_error = result.timed_out or result.exit_code != 0
    if result.timed_out:
        status = "TIMEOUT"
    elif is_error:
        status = "ERROR"
    else:
        status = "OK"
    header = f"**{name}** {status}"
    lines = [
        header,
        f"  exit_code: {result.exit_code}",
        f"  script: {result.script_path}",
    ]
    if result.stdout:
        lines.append("")
        lines.append("stdout:")
        lines.append(result.stdout.rstrip())
    if result.stderr:
        lines.append("")
        lines.append("stderr:")
        lines.append(result.stderr.rstrip())
    return types.CallToolResult(
        content=[types.TextContent(type="text", text="\n".join(lines))],
        isError=is_error,
    )


@click.command()
def main() -> int:
    """Headless FreeCAD MCP server (stdio)."""
    # Surface binary-resolution failure at boot rather than on first tool call.
    try:
        binary = resolve_freecadcmd()
        log.info("using freecadcmd: %s", binary)
    except FreeCADNotFound as exc:
        log.warning("freecadcmd not resolvable at startup: %s", exc)

    app = Server("freecad-headless-mcp")

    @app.list_tools()
    async def list_tools() -> list[types.Tool]:
        return TOOLS

    @app.call_tool()
    async def call_tool(
        name: str,
        arguments: dict,
    ) -> types.CallToolResult:
        if name not in _TOOLS_BY_NAME:
            raise ValueError(f"Unknown tool: {name}")

        try:
            if name == "freecad_exec_script":
                result = exec_script(
                    arguments["script"],
                    timeout_s=arguments.get("timeout_s", DEFAULT_TIMEOUT_S),
                )
            elif name == "freecad_export":
                result = export(
                    arguments["input_fcstd"],
                    arguments["output_path"],
                    arguments["format"],
                )
            elif name == "freecad_inspect":
                result = inspect(arguments["input_fcstd"])
            else:
                raise ValueError(f"Unhandled tool: {name}")
        except (FreeCADNotFound, FileNotFoundError, ValueError) as exc:
            return types.CallToolResult(
                content=[
                    types.TextContent(
                        type="text",
                        text=f"**{name}** ERROR\n  {type(exc).__name__}: {exc}",
                    )
                ],
                isError=True,
            )

        return _format_run(name, result)

    from mcp.server.stdio import stdio_server

    async def arun() -> None:
        async with stdio_server() as streams:
            await app.run(streams[0], streams[1], app.create_initialization_options())

    anyio.run(arun)
    return 0
