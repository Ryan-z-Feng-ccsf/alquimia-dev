# Conventions for mcp_alquimia

Naming, docstring, test and commit rules. C and Fortran follow the rules in the root
[AGENTS.md](../AGENTS.md) §3.

## Naming

- **Python:** PEP 8 form: `snake_case` functions and variables, `CamelCase` classes,
  `UPPER_CASE` constants.
- **Vocabulary**, local variables included, comes from the actual Alquimia C/Fortran names
  (`num_primary`, `primary_names`, `total_mobile`, `aqueous_pressure`,
  `primary_activity_coeff`, `condition_name`, `engine_name`). Loop indices like `i` are fine.
- **Client-facing JSON keys keep their current names.** The eval scorer reads `pH`,
  `aqueous_total.X`, `immobile_total.X`, `mineral_volume_fraction.X`, `time`, `dt`,
  `total_steps`. The MCP naming table in [AGENTS.md](AGENTS.md) maps each to its Alquimia name.
- **File and folder names** identify the component's role and, for case-specific code, the
  chemistry engine and scenario: `simulation/engine_client.py`, `run_pflotran_calcite.py`,
  `engine_process/alquimia_engine_process.c`, not `helpers.py`, `calcite.py` or `native/`.

## Docstrings and comments

- Google style for modules, classes, functions and methods. Start with a concise summary; add
  `Args:`, `Returns:` (or `Yields:`), `Raises:` and `Attributes:` where they apply. Omit empty
  sections, and give simple, self-explanatory functions a one-line docstring.
- Document parameter units, return structure, side effects and errors that affect callers.
  Keep inline comments for implementation rationale.
- Tool docstrings are the tool descriptions: only the summary paragraph and the `Args:` entries
  reach the model (DESIGN.md §2).
- Comment only logic the code can't explain by itself; no comments that restate the code.
- Update comments in the same change as the code they describe. Keep existing comments and
  TODOs unless the code they refer to is removed.

## Tests

- Test names are behaviour sentences: `test_<subject>_<does_something>`.
- Every test module has a one-line docstring. A test has one only when its name can't carry the
  reason (e.g. it cites `reaction.F90:3616`).
- Async files use module-level `pytestmark = pytest.mark.anyio` (combined with `native` as a
  list).
- Shared fixtures live in `conftest.py`: `anyio_backend` once in `tests/conftest.py`, `call()` in
  `tests/server/conftest.py`.
- Module-level test data constants are `UPPER_CASE`.
- Engine names are constants in `src/mcp_alquimia/cases/registry.py`: `PFLOTRAN = "PFloTran"`,
  `CRUNCHFLOW = "CrunchFlow"`, `ONNX = "ONNX"` (mirroring `kAlquimiaStringPFloTran` etc.),
  imported by src and tests. Test-only values (case names like `"calcite-short"`, shared sample
  data, `EngineCase`, `ENGINE_CASES`) go in `tests/shared_test_data.py`;
  `subprocess_test_utils.py` keeps only subprocess runners.

## Commit messages

```
feat(mcp): expose auxiliary output in react

mcp_alquimia/src/mcp_alquimia/response/contract.py:
- Add mineral_saturation_index to the react state.
- Return null with a reason for fields the engine does not fill.

mcp_alquimia/engine_process/alquimia_engine_process_helpers.c:
- Send GetAuxiliaryOutput vectors in Snapshot().

Notes: <optional — why, follow-ups, related eval results>
```

- Types: `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`.
- Scopes, lowercase: `mcp`, `onnx`, `drivers`, `cmake`, `ci`, `benchmarks`, `alquimia`.
- Subject imperative, at most 72 characters, no final period.
- Body: one section per file, headed by its repository-root path and a colon; bullets start
  uppercase and end with a period. An optional final `Notes:` paragraph.
