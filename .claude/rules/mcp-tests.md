---
paths:
  - "mcp_alquimia/tests/**"
---

# MCP server: test rules

- Unit tests mirror src: `tests/mcp_alquimia/<subpackage>/test_<module>.py` tests
  `src/mcp_alquimia/<subpackage>/<module>.py`. `tests/integration/` runs the real engines,
  `tests/containers/` covers `containers/`; shared helpers stay at the `tests/` root.
- Name tests as behaviour sentences: `test_<subject>_<does_something>`.
- Every test module has a one-line docstring; every test has a docstring.
- Every `assert` has a message.
- Async files use module-level `pytestmark = pytest.mark.anyio`
  (`[pytest.mark.native, pytest.mark.anyio]` for native).
- Shared fixtures live in `conftest.py`: `anyio_backend` once in `tests/conftest.py`, the `call`
  tool caller in `tests/mcp_alquimia/server/conftest.py`.
- Module-level test data constants are `UPPER_CASE`.
- Import engine names from `mcp_alquimia.cases.registry` (`PFLOTRAN`, `CRUNCHFLOW`). Put
  test-only values (case names such as `CALCITE_SHORT`, shared sample data, `EngineCase`,
  `ENGINE_CASES`) in `tests/shared_test_data.py`. `subprocess_test_utils.py` holds only
  subprocess runners; `mcp_tool_result.py` holds `payload()`.
- Parametrize over constants, never engine or case string literals. The one exception is the
  `CFG` table in `tests/mcp_alquimia/cases/test_registry.py`, which checks the registry against
  independently written names.
- Order: module docstring, imports, `pytestmark`, constants, fixtures, tests.
- One blank line separates acting from asserting; no `# Arrange` / `# Act` comments.

## Template

Follow it strictly in new test modules.

```python
"""<One line: what behaviour of <module> this file checks>."""

import json                                   # 1. standard library
from pathlib import Path

import pytest                                 # 2. third party

from mcp_alquimia.cases.registry import CRUNCHFLOW, PFLOTRAN    # 3. mcp_alquimia
from mcp_alquimia.<package>.<module> import <function>

from shared_test_data import CALCITE_SHORT    # 4. test helpers

pytestmark = pytest.mark.anyio                # async files only

SAMPLE_TOTALS = {"Ca++": 1e-3}                # module data: UPPER_CASE, after pytestmark


@pytest.fixture
def snapshot():                               # module-only fixtures here; shared ones in conftest.py
    ...


@pytest.mark.parametrize("engine", [PFLOTRAN, CRUNCHFLOW])
def test_<subject>_<does_something>(engine, snapshot):
    """<What the test checks>."""
    result = <function>(snapshot, engine)

    assert result["pH"] is None, "pH -100 should become null"
```
