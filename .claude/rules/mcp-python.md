---
paths:
  - "mcp_alquimia/src/**"
  - "mcp_alquimia/scripts/**"
  - "mcp_alquimia/build_tools/**"
---

# MCP server: Python rules

## Naming

- PEP 8: `snake_case` functions and variables, `CamelCase` classes, `UPPER_CASE` constants.
- Take vocabulary, local variables included, from the Alquimia C/Fortran names
  (`num_primary`, `primary_names`, `total_mobile`, `aqueous_pressure`,
  `primary_activity_coeff`, `condition_name`, `engine_name`). Loop indices like `i` are fine.
- Never rename client-facing JSON keys. The eval scorer reads `pH`, `aqueous_total.X`,
  `immobile_total.X`, `mineral_volume_fraction.X`, `time`, `dt`, `total_steps`. The MCP naming
  table in `mcp_alquimia/AGENTS.md` maps each to its Alquimia name.
- Name files and folders by role and, for case-specific code, by engine and scenario:
  `simulation/engine_client.py`, `run_pflotran_calcite.py`, not `helpers.py`, `calcite.py` or
  `native/`.
- Engine names are the constants in `cases/registry.py` (`PFLOTRAN`, `CRUNCHFLOW`, `ONNX`);
  never write the string literals elsewhere.

## Docstrings and comments

- Google-style docstrings on modules, classes, functions and methods: a concise summary, then
  `Args:`, `Returns:` (or `Yields:`), `Raises:`, `Attributes:` where they apply. Omit empty
  sections; a simple function gets a one-line docstring.
- Document parameter units, return structure, side effects and errors that affect callers.
- Tool docstrings are the tool descriptions: only the summary paragraph and the `Args:` entries
  reach the model (DESIGN.md §2). Write them for the model.
- Comment only logic the code cannot explain; never restate the code.
- Update comments in the same change as their code. Keep existing comments and TODOs unless
  the code they refer to is removed.
