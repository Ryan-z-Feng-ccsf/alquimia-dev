# Alquimia MCP server: design notes

For developers and agents working in `mcp_alquimia/`[AGENTS.md](AGENTS.md) has the build,
test and run commands, [README.md](README.md) covers usage, and `docs/` holds the manuals served
to clients through `search_docs`; this file is the map of how the pieces fit and why. Read it
before scanning the code. Update it whenever you change a contract, a rule or a decision listed
here.

**Design target: small and local models.** Tool shapes and responses are made for clients that
are small or run locally: few optional arguments, an explicit null with a reason instead of a
placeholder value, and compact values keyed by name.

How paths are written:
- Python modules (`server/`, `simulation/`, `response/`, `requests/`, `cases/`, `chemistry/`,
  `utils/`) are under `src/mcp_alquimia/`.
- `engine_process/`, `build_tools/`, `tests/`, `docs/` and `containers/` are under
  `mcp_alquimia/`.
- `alquimia/` is the core library, and `build/` is at the repository root.

## 1. Data flow

```
MCP client (stdio, or streamable HTTP with --transport http)
  │  tool call: list_cases, get_chemistry, setup, react, get_speciation, close,
  │             search_docs, read_doc
  ▼
server/simulation_tools.py, server/manual_tools.py    tool definitions
server/protocol.py  invoke()                          worker thread; ValidationError/engine
  │                                                   errors → ToolError; to_json(shape(result))
  ▼
requests/setup.py SetupRequest, requests/time_config.py TimeConfigRequest
  │    strict pydantic, extra=forbid; requests/coercion.py accepts quoted numbers
  ▼
simulation/sessions.py  SessionManager                one lock per connection; session =
  │    setup: cases/registry.get_case → cases/catalog.stage_case (copies the .in into
  │    the run dir and patches chemistry through chemistry/patch.py) → engine process
  ▼
simulation/engine_client.py  AlquimiaEngineProcess   one JSON line per request over stdin;
  │    replies come back on --response-fd           (request < 16 KB, reply < 8 MiB)
  ▼
engine_process/alquimia_engine_process.c             C process, one per session
engine_process/alquimia_engine_process_helpers.c     ExecuteEngineProcessRequest() dispatches
  │    operations: setup, initialize, react {dt, max_steps}, get_results, close
  ▼
alquimia/ (CreateAlquimiaInterface, ReactionStepOperatorSplit, GetAuxiliaryOutput)
  ▼
PFLOTRAN | CrunchFlow | ONNX surrogate
```

The return path is raw snapshot → `SessionManager` (appends it to `history` and writes
`simulation_results.json`) → `response/contract.py` shape_* → JSON text to the client.

- **One process per session.** Engine state lives in C and persists across `react` calls.
  A native failure ends the session; invalid arguments do not.
- **The step loop runs in C.** A single `react` request runs `max_steps` steps. After every
  step, C calls `RefreshAuxiliaryOutput` (porosity reset plus `GetAuxiliaryOutput`), so one
  call of n steps equals n single-step calls bit for bit. The limit `kMaxReactSteps = 10000`
  is mirrored as `MAX_REACT_STEPS` in `requests/time_config.py`.
- **Run artifacts** go under `--run-root` (default `~/.alquimia/runs/<session_id>/`): the
  staged `.in`, `simulation_request.json`, `operations.jsonl`, `simulation_results.json`
  (full-precision history) and `engine_output.log`.

## 2. Contracts

### C request (Python → engine process)
One JSON object per line with an `operation`. Keys use Alquimia names.

- **`setup`:** `engine`, `input_file`, `condition_name`, `water_density`, `temperature`,
  `aqueous_pressure`, `porosity`, `volume`, `saturation` (built by `cases/catalog.py`
  `build_setup` from `SetupRequest`, whose fields have the same names).
- **`react`:** `dt`, `max_steps`. `initialize`, `get_results` and `close` take no arguments.

### C reply (engine process → Python)
Every reply is `{"success": true, "result": …}` or
`{"success": false, "error": {operation, code, message}}`.

- **`setup` result:** `primary_names`, `mineral_names`, `gas_names`,
  `aqueous_kinetic_names` (name lists; they fix the order of every vector) and `functionality`
  `{temperature_dependent, pressure_dependent, porosity_update}`.
- **Snapshot** (`initialize`, `react`, `get_results`): `time`, `total_steps`, `pH`,
  `temperature`, `porosity`, plus these vectors:
  - `total_mobile`, `total_immobile` and `mineral_volume_fraction`, from `AlquimiaState`;
  - `mineral_saturation_index`, `mineral_reaction_rate`, `gas_partial_pressure`,
    `aqueous_kinetic_rate`, `primary_free_ion_concentration` and `primary_activity_coeff`,
    passed on exactly as each engine reports them. ONNX sends none of these, and its `pH` is
    null.
- **Non-finite values:** any NaN or Inf in a snapshot fails the session.
- **Secondary species are never sent,** because Alquimia does not name them.

### Client response (Python → MCP client)
Built by `response/contract.py`:

- **`shape_metadata`** turns the vectors into name-keyed maps and rounds values to 6
  significant digits, pH to 3 decimals (`utils/numerics.py`).
- **`setup`** sends `units` once (`utils/units.RESPONSE_UNITS`); later responses carry no units.
- **`react`** returns `time` (cumulative), `steps` (this call), `total_steps`, `dt` and `state`.
- **`get_speciation`** reads `SessionManager.latest_state` (no engine call) and returns
  `free_ion_concentration` and `activity_coefficient`.
- **Tool descriptions** come from docstrings (`server/schema.py`): only the summary paragraph and
  the `Args:` entries reach the model. Paragraphs in between are developer notes.
- **The eval scorer** (`build/mcp_alquimia/model_eval/grader/score_model_eval.py`) reads response
  fields by name: `pH`, `aqueous_total.X`, `immobile_total.X`, `mineral_volume_fraction.X`,
  `time`, `dt`, `total_steps`. Renaming any of them breaks the eval.

## 3. Response rules

- **Functionality flags:** shown in `state` only when false, placed after the setting they
  qualify. A true flag is noise. See `docs/alquimia/engine_functionality.md`.
- **null versus 0.** Alquimia allocates the auxiliary vectors zero-filled, so a field an engine
  never fills reads as 0.
  - An empty name list means the key is omitted.
  - A field the engine doesn't provide is `null`, with the reason in `state.unavailable`.
  - A field the engine does provide is always sent, 0 included.

  The per-engine table is in `response/engine_output_support.py`; the docs version is in
  `engine_functionality.md`.
- **Per-engine conversions,** done in `normalize_auxiliary`:

  | Engine | Raw value | Becomes |
  |---|---|---|
  | PFLOTRAN | saturation index as Q/K | log10, or null when Q/K = 0 |
  | CrunchFlow | activity coefficient as ln γ | γ (a raw 0 means γ = 1) |
  | CrunchFlow | saturation index -500 (monod or irreversible mineral) | null |
  | Both | pH -100 (no H+ in the case) | null |
  | Both | `aqueous_kinetic_rate` (never filled) | null |
  | PFLOTRAN | gases (`num_gases = 0`) | key absent |
- **Warnings** come from `response/state_validity.py` and are added to `setup` and `react`
  responses only when there are any. All checks run on the converted values:
  - **PFLOTRAN frozen total:** an aqueous total at or below 1e-40, negative included, is restored
    every step by `RStep` (`reaction.F90:3616-3629, 3725-3734`). The warning is about the
    freeze, not the sign.
  - **Impossible negatives:** `immobile_total`, `mineral_volume_fraction`,
    `gas_partial_pressure`, free ions, and aqueous totals other than `SIGNED_TOTAL_COMPONENTS`
    (H+, OH-, e-, O2(aq), H2(aq)).
  - **γ ≤ 0,** or a free ion of 0 when the total is positive.
  - **A dissolution rate** for a mineral that is absent and undersaturated.

  Mineral rates and saturation indices are signed by definition and never flagged for sign.
- **Setup warnings** about the request itself (atypical chemistry values, physical settings, a
  changed setting the engine ignores) come from `requests/setup.py` and
  `chemistry/value_limits.py`.

## 4. Requests and chemistry edits

- **Cases** are defined in code (`cases/registry.py`): a name, `.in` files per engine, a
  description and default `dt`/`max_steps`. The `*.cfg` files are for the original batch driver
  only.
- **Chemistry edits** (`setup`'s `request.chemistry`) are written into the staged copy of the
  `.in`.
  - `chemistry/input_document.py` parses the file into a lossless block tree, so an unedited
    file renders back byte for byte.
  - `chemistry/pflotran.py` and `chemistry/crunchflow.py` read it per engine.
  - `chemistry/patch.py` edits it token by token.
- **Units:** values are engine-independent (`utils/units.CHEMISTRY_UNITS`). CrunchFlow's mol/kg
  is converted with the water density.
- **Limits** are in `chemistry/value_limits.py`. Outside the allowed range a value is rejected;
  outside the typical range it is accepted with a warning. `get_chemistry` reports both ranges.
- **The C side re-checks physical ranges in `SetupEngineProcessSession()`.** Keep it in sync
  with `SetupRequest`.
