# freecad-headless-mcp

Headless FreeCAD MCP server. Drives FreeCAD via `freecadcmd` subprocess — no GUI, no socket bridge — so it can run inside a Cowork-style cloud sandbox alongside an apt-installed FreeCAD.

For interactive desktop work, use the sibling `freecad` MCP server (neka-nat/freecad-mcp) instead — that one talks to a running FreeCAD GUI.

## Tools

| Name | Purpose |
| --- | --- |
| `freecad_exec_script` | Run arbitrary FreeCAD Python (the escape hatch — most operations are expressible this way). |
| `freecad_export` | Open `.FCStd`, export every shape to STEP / STL / IGES. |
| `freecad_inspect` | Open `.FCStd`, emit a JSON summary (objects, types, volumes, bboxes). |

## Config (env vars)

| Var | Default | Purpose |
| --- | --- | --- |
| `FREECADCMD_PATH` | `/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd` on macOS, else `which freecadcmd` | Path to the headless FreeCAD binary. |
| `FREECAD_HEADLESS_WORKDIR` | `/tmp/freecad-headless-mcp` | Scratch dir; scripts are written here for an audit trail (not auto-cleaned). |
| `FREECAD_HEADLESS_MAX_OUTPUT_BYTES` | `1048576` | Cap on stdout/stderr bytes returned to the LLM. |

## Development

```bash
uv sync --dev
uv run pytest -v          # integration tests against real freecadcmd
uv run ruff check
uv run freecad-headless-mcp --help
```

Tests are auto-skipped if `freecadcmd` is not on the system.

## Cowork sandbox

Sandbox setup is declared in `.devcontainer/devcontainer.json`. Assumes:

1. Cowork honours the devcontainer.json convention. **If it doesn't**, swap to your harness's actual setup file.
2. `apt install freecad` works in the sandbox.
3. The sandbox clones this repo at boot.

Override `FREECADCMD_PATH=/usr/bin/freecadcmd` (or wherever apt drops it) in the sandbox env.

## Wiring into Claude Code

Add to `~/.claude.json` under `mcpServers`:

```json
"freecad-headless": {
  "type": "stdio",
  "command": "uv",
  "args": ["--directory", "/Users/mallalieut/dev/mcp/freecad-headless-mcp", "run", "freecad-headless-mcp"],
  "env": {}
}
```
