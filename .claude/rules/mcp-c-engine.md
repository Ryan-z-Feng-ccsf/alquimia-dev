---
paths:
  - "mcp_alquimia/engine_process/**"
---

# MCP server: C engine process rules

Follow the root `AGENTS.md` §3; these rules cover what it leaves open, matching `alquimia/`.

- Braces: a function's opening brace on its own line; control-flow braces on the same line
  (`if (...) {`, `} else {`). A one-statement body may omit them. No trailing whitespace.
- Doxygen (`/** @brief … @param … @return … */`) on every function: in the header for
  exported functions, at the definition for `static` ones, never both. Headers use only
  `/* */`; function bodies use `//`.
- Exported functions carry `EngineProcess` (`EngineProcessSend`,
  `ExecuteEngineProcessRequest`) so they cannot clash with Alquimia or cJSON symbols. Helpers on
  an Alquimia type use Verb-Alquimia-Noun (`AddAlquimiaVectorDoubleToJson`).
- Locals use the Alquimia interface's names (`engine_name`, `input_file`, `condition_name`).
- Wire keys use Alquimia names (`primary_names`, `water_density`, `condition_name`). Change the
  C writer or reader, the Python side, `tests/fake_engine_process.py` and DESIGN.md §2
  together.
