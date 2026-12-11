# Alquimia MCP server: guide for agents

Start here before working in `mcp_alquimia/`. This file says how to build, test and run, and
where things are. [DESIGN.md](DESIGN.md) explains how the pieces fit and why;
[CONVENTIONS.md](CONVENTIONS.md) has the naming, test and commit rules; [README.md](README.md)
describes the tools for people running the server.

**Engines:** the MCP server targets PFloTran and CrunchFlow. ONNX is ruled out of the MCP
design; don't add ONNX cases, tools, docs or tests.

**Keep DESIGN.md current:** update it in the same change whenever you alter a contract, a
response rule or a decision it lists.

**Check the Alquimia API before calling something an issue:** when a setting seems to have no
effect or output seems missing, read `alquimia/alquimia_containers.h`, `alquimia_interface.h`
and what each engine sets in `GetEngineFunctionality`. Classify it as declared by the API
(documented in `docs/alquimia/engine_functionality.md`), an MCP design choice, or a real bug;
only a real bug goes in `docs/alquimia/known_issues.md`.

## Quick start

Commands run from `mcp_alquimia/` unless noted. Alquimia with PFLOTRAN and CrunchFlow must
already be installed in the repository's `build/install`.

```bash
uv sync --group test                                     # creates .venv
.venv/bin/python build_tools/build_alquimia_engine_process.py
.venv/bin/python tests/run_pytest_pipeline.py            # builds, then runs all tests
uv run mcp-alquimia                                      # stdio server
```

## Build, test, run

- **Engine process:** `build_tools/build_alquimia_engine_process.py` runs `mpicc` against
  `build/install` (no CMake target) and writes `build/mcp_alquimia/bin/alquimia_engine_process`.
- **Docs index:** `build_tools/build_manual_index.py` with the three `--source` arguments in
  [docs/README.md](docs/README.md); it writes `build/mcp_alquimia/manual_index.sqlite`.
- **Tests:** `.venv/bin/python tests/run_pytest_pipeline.py` builds first, then runs
  everything; `--skip-build -- -m native` runs only the tests that need the real engines.
  Reports go to `build/mcp_alquimia/test_reports/`.
  - `tests/fake_engine_process.py` replaces the C process in `tests/mcp_alquimia/server/`.
  - `tests/integration/` runs the real engines.
- **Container:** `containers/Dockerfile`; the entrypoint's run root is `/.alquimia/runs`. See
  [containers/README.md](containers/README.md).
- **Generated artifacts:** executables, the docs index and test reports go under the
  repository's `build/mcp_alquimia/`, never inside the `mcp_alquimia/` source package.

## Where to look

Python modules are under `src/mcp_alquimia/`.

| Task | Files |
|---|---|
| Add or change a tool | `server/simulation_tools.py`, `server/manual_tools.py`; descriptions come from docstrings (`server/schema.py`) |
| Change request validation | `requests/setup.py`, `requests/time_config.py`, `requests/coercion.py` |
| Add a case | `cases/registry.py`; staging in `cases/catalog.py` |
| Edit chemistry in input files | `chemistry/input_document.py`, `chemistry/pflotran.py`, `chemistry/crunchflow.py`, `chemistry/patch.py`; limits in `chemistry/value_limits.py` |
| Change what a response contains | `response/contract.py`; per-engine output in `response/engine_output_support.py`; warnings in `response/state_validity.py` |
| Units and rounding | `utils/units.py`, `utils/numerics.py` |
| Session lifecycle, run artifacts | `simulation/sessions.py`, `simulation/engine_client.py` |
| Engine process (C) | `engine_process/alquimia_engine_process.c`, `engine_process/alquimia_engine_process_helpers.c` |
| Docs served to clients | `docs/`, `manuals/search.py`, `build_tools/build_manual_index.py` |
| Run a case without MCP | `scripts/run_batch_chem_case.py` |

## Pitfalls

Each line: pitfall → where it is explained · the test that guards it.

- H+, OH-, e-, O2(aq), H2(aq) totals may be negative → DESIGN.md §3 Warnings ·
  `test_negative_total_is_impossible_except_for_signed_components`
- PFLOTRAN freezes an aqueous total at or below 1e-40 → DESIGN.md §3 Warnings ·
  `test_pflotran_total_at_floor_is_frozen`, `test_stdio_native_pflotran_freezes_a_negative_h_total`
- CrunchFlow reports the activity coefficient as ln γ → DESIGN.md §3 Per-engine conversions ·
  `test_saturation_index_and_activity_use_common_scales`
- PFLOTRAN reports the saturation index as Q/K → DESIGN.md §3 Per-engine conversions ·
  `test_saturation_index_and_activity_use_common_scales`, `test_zero_q_over_k_is_null_with_reason`
- pH -100 means no H+ in the case → DESIGN.md §3 Per-engine conversions ·
  `test_ph_minus_100_is_null_with_reason`
- CrunchFlow saturation index -500 marks a monod or irreversible mineral → DESIGN.md §3
  Per-engine conversions · `test_crunchflow_minus_500_saturation_index_is_null_with_reason`
- Auxiliary vectors are zero-filled, so an unfilled field reads as 0 → DESIGN.md §3 null versus
  0 · `test_unprovided_field_is_null_with_reason_not_zero`
- Doc section ids such as `alquimia/known-issues/12` depend on heading order, and the eval
  cites some of them → [docs/README.md](docs/README.md) ·
  `test_eval_cited_section_ids_keep_their_titles`

## MCP naming

Client-facing JSON keys whose names differ from Alquimia's (`alquimia/alquimia_containers.h`).
They stay as they are because the eval scorer and clients read them. Python internals use the
Alquimia names. Keys not listed match Alquimia (`porosity`, `temperature`, `volume`,
`saturation`, `pH`, `mineral_volume_fraction`, `mineral_saturation_index`,
`gas_partial_pressure`, `aqueous_kinetic_rate`, the functionality flags) or have no Alquimia
counterpart (`time`, `dt`, `steps`, `total_steps`, `session_id`).

| Client key | Alquimia name | Where |
|---|---|---|
| `density` | `AlquimiaState.water_density` | setup request, setup `settings`, `units` |
| `pressure` | `AlquimiaState.aqueous_pressure` | setup request, setup `settings`, `units` |
| `initial_condition` | `AlquimiaGeochemicalCondition.name` | setup request |
| `aqueous.<name>` | `AlquimiaAqueousConstraint` (`primary_species_name`) | get_chemistry, `chemistry` request |
| `aqueous.<name>.constraint` | `AlquimiaAqueousConstraint.constraint_type` | get_chemistry |
| `aqueous.<name>.associated` | `AlquimiaAqueousConstraint.associated_species` | get_chemistry |
| `minerals.<name>` | `AlquimiaMineralConstraint` (`mineral_name`) | get_chemistry, `chemistry` request |
| `minerals.<name>.surface_area` | `AlquimiaMineralConstraint.specific_surface_area` | get_chemistry, `chemistry` request |
| `rates.<name>` | `AlquimiaProperties.mineral_rate_cnst` | get_chemistry, `chemistry` request |
| `aqueous_total` | `AlquimiaState.total_mobile` | setup and react `state` |
| `immobile_total` | `AlquimiaState.total_immobile` | setup and react `state` |
| `mineral_rate` | `AlquimiaAuxiliaryOutputData.mineral_reaction_rate` | setup and react `state` |
| `free_ion_concentration` | `AlquimiaAuxiliaryOutputData.primary_free_ion_concentration` | get_speciation |
| `activity_coefficient` | `AlquimiaAuxiliaryOutputData.primary_activity_coeff` | get_speciation |

### Engine process wire (until step 5)

JSON keys between Python and the C engine process that do not use Alquimia names yet. When you
rename one, change both ends.

| Wire key | Alquimia name | Written | Read |
|---|---|---|---|
| `primary_species` (setup result) | `primary_names` | `engine_process/alquimia_engine_process_helpers.c:380` | `response/contract.py` `_NAMED_GROUPS`, `shape_speciation`; `response/state_validity.py` `_NONNEGATIVE_GROUPS`, `state_warnings` |
| `minerals` (setup result) | `mineral_names` | `alquimia_engine_process_helpers.c:382` | `response/contract.py` `_NAMED_GROUPS`, `_AUXILIARY_GROUPS`; `response/state_validity.py` `_NONNEGATIVE_GROUPS`, `state_warnings` |
| `gases` (setup result) | `gas_names` | `alquimia_engine_process_helpers.c:385` | `response/contract.py` `_AUXILIARY_GROUPS`; `response/state_validity.py` `_NONNEGATIVE_GROUPS` |
| `aqueous_kinetics` (setup result) | `aqueous_kinetic_names` | `alquimia_engine_process_helpers.c:388` | `response/contract.py` `_AUXILIARY_GROUPS` |
| `temperature_celsius` (snapshot) | `temperature` | `alquimia_engine_process_helpers.c:285` | `response/contract.py` `_PHYSICAL_FIELDS` |
| `density` (setup request) | `water_density` | `cases/catalog.py` `build_setup` (`SetupRequest.physical`) | `alquimia_engine_process_helpers.c:314` |
| `pressure` (setup request) | `aqueous_pressure` | `cases/catalog.py` `build_setup` (`SetupRequest.physical`) | `alquimia_engine_process_helpers.c:316` |
| `initial_condition` (setup request) | `condition_name` | `cases/catalog.py` `build_setup` | `alquimia_engine_process_helpers.c:307` |

`tests/fake_engine_process.py` uses the same keys.
