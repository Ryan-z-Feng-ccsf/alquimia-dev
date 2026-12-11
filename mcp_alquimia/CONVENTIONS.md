# Conventions for mcp_alquimia

Naming, docstring, test and commit rules. C and Fortran follow the rules in the root
[AGENTS.md](../AGENTS.md) §3, and the engine process C code also follows "C engine process"
below.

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

## C engine process

Rules for `engine_process/`, matching `alquimia/` where the root AGENTS.md §3 is silent.

- **Braces:** a function's opening brace on its own line; control-flow braces on the same line
  (`if (...) {`, `} else {`). A one-statement body may omit them. No trailing whitespace.
- **Comments:** Doxygen (`/** @brief … @param … @return … */`) on every function: in the
  header for exported functions, at the definition for `static` ones, never both. Headers use
  only `/* */`; inside function bodies use `//`.
- **Names:** exported functions carry `EngineProcess` (`EngineProcessSend`,
  `ExecuteEngineProcessRequest`) so they cannot clash with Alquimia or cJSON symbols. Helpers
  on an Alquimia type use Verb-Alquimia-Noun (`AddAlquimiaVectorDoubleToJson`). Locals use the
  Alquimia interface's names (`engine_name`, `input_file`, `condition_name`).
- **Wire keys** use Alquimia names (`primary_names`, `water_density`, `condition_name`); change
  the C writer or reader, the Python side, `tests/fake_engine_process.py` and DESIGN.md §2
  together.

## Tests

- Unit tests mirror src: `tests/mcp_alquimia/<subpackage>/test_<module>.py` tests
  `src/mcp_alquimia/<subpackage>/<module>.py`. `tests/integration/` runs the real engines,
  `tests/containers/` covers `containers/`, and shared helpers stay at the `tests/` root.
- Test names are behaviour sentences: `test_<subject>_<does_something>`.
- Every test module has a one-line docstring.
- Async files use module-level `pytestmark = pytest.mark.anyio` (combined with `native` as a
  list).
- Shared fixtures live in `conftest.py`: `anyio_backend` once in `tests/conftest.py`, the `call`
  tool caller in `tests/mcp_alquimia/server/conftest.py`.
- Module-level test data constants are `UPPER_CASE`.
- Engine names are constants in `src/mcp_alquimia/cases/registry.py`: `PFLOTRAN = "PFloTran"`,
  `CRUNCHFLOW = "CrunchFlow"`, `ONNX = "ONNX"` (mirroring `kAlquimiaStringPFloTran` etc.),
  imported by src and tests. Test-only values (case names like `"calcite-short"`, shared sample
  data, `EngineCase`, `ENGINE_CASES`) go in `tests/shared_test_data.py`;
  `subprocess_test_utils.py` keeps only subprocess runners; `mcp_tool_result.py` holds `payload()`,
  which parses a tool result for pytest and the container smoke script.
- New tests follow the template below strictly and give every `assert` a message.

### Test module template

```python
"""<One line: what behaviour of <module> this file checks>."""

import json                                   # 1. standard library
from pathlib import Path

import pytest                                 # 2. third party

from mcp_alquimia.cases.registry import CRUNCHFLOW, PFLOTRAN    # 3. mcp_alquimia
from mcp_alquimia.<package>.<module> import <function>

from shared_test_data import CALCITE_SHORT    # 4. test helpers

pytestmark = pytest.mark.anyio                # async files only; [pytest.mark.native, pytest.mark.anyio] for native

SAMPLE_TOTALS = {"Ca++": 1e-3}                # module data: UPPER_CASE, after pytestmark


@pytest.fixture
def snapshot():                               # module-only fixtures here; shared ones in conftest.py
    ...


@pytest.mark.parametrize("engine", [PFLOTRAN, CRUNCHFLOW])
def test_<subject>_<does_something>(engine, snapshot):
    "docstring"
    result = <function>(snapshot, engine)

    assert result["pH"] is None, "pH -100 should become null"
```

- Order: module docstring, imports, `pytestmark`, constants, fixtures, tests.
- One blank line separates acting from asserting; no `# Arrange` / `# Act` comments.
- Parametrize over constants, never engine or case string literals.

## Commit messages

```
feat(mcp): expose auxiliary output in react

- Send GetAuxiliaryOutput vectors in CreateEngineProcessSnapshot() from
  the C engine process.
- Expose mineral_saturation_index in the react state, returning null with a
  reason when an engine does not fill a field.

Notes: <optional — why, follow-ups, related eval results>
```

- Types: `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`.
- Scopes, lowercase: `mcp`, `onnx`, `drivers`, `cmake`, `ci`, `benchmarks`, `alquimia`.
- Subject imperative, at most 72 characters, no final period.
- Body: concise bullets grouped by change (not one section per file); bullets start uppercase
  and end with a period, wrapped at ~72 characters. Omit the body for trivial changes. An
  optional final `Notes:` paragraph.
