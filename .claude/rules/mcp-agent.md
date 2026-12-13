---
paths:
  - "mcp_alquimia/**"
---

# MCP server: rules for agents

- Before working in `mcp_alquimia/`, read `mcp_alquimia/AGENTS.md` (where things are,
  pitfalls, MCP naming).
- The MCP server targets PFloTran and CrunchFlow only. Never add ONNX cases, tools, docs or
  tests.
- Update `mcp_alquimia/DESIGN.md` in the same change whenever you alter a contract, a response
  rule or a decision it lists.
- Before calling a missing output or an ignored setting an issue, read
  `alquimia/alquimia_containers.h`, `alquimia/alquimia_interface.h` and each engine's
  `GetEngineFunctionality`. Classify it as declared by the API (document in
  `docs/alquimia/engine_functionality.md`), an MCP design choice, or a real bug. Only a real
  bug goes in `docs/alquimia/known_issues.md`.
- Write generated artifacts (executables, the docs index, test reports) under the repository's
  `build/mcp_alquimia/`, never inside the `mcp_alquimia/` source package.

## Commands

Run from `mcp_alquimia/`. Alquimia with PFLOTRAN and CrunchFlow must already be installed in
the repository's `build/install`.

```bash
uv sync --group test                                          # creates .venv
.venv/bin/python build_tools/build_alquimia_engine_process.py # mpicc → build/mcp_alquimia/bin/
.venv/bin/python tests/run_pytest_pipeline.py                 # builds, then runs all tests
.venv/bin/python tests/run_pytest_pipeline.py --skip-build -- -m native  # real engines only
uv run mcp-alquimia                                           # stdio server
```

- Docs index: `build_tools/build_manual_index.py` with the three `--source` arguments in
  `docs/README.md`; it writes `build/mcp_alquimia/manual_index.sqlite`.
- Test reports go to `build/mcp_alquimia/test_reports/`.
- Container: `containers/Dockerfile`; see `containers/README.md`.

## Checks

A `PostToolUse` hook (`.claude/hooks/check_mcp_edit.sh`) checks every edited file under
`mcp_alquimia/` and reports failures back; fix them before moving on. Before asking for a
commit, run:

```bash
uv run --group lint ruff check src scripts build_tools tests
.venv/bin/python build_tools/check_conventions.py --diff $(git diff --name-only HEAD -- . | sed 's|^mcp_alquimia/||')
```
