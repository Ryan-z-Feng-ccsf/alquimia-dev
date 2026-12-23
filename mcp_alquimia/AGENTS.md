# Alquimia MCP server: guide for agents

Reference for working in `mcp_alquimia/`: where things are, known pitfalls and the MCP naming
table. The rules (what you must do, and the build, test and run commands) are in
`.claude/rules/mcp-*.md` and `.claude/rules/commits.md`. [DESIGN.md](DESIGN.md) explains how
the pieces fit and why; [README.md](README.md) describes the tools for people running the
server.

## Where to look

Python modules are under `src/mcp_alquimia/`.

| Task | Files |
|---|---|
| Add or change a tool | `server/simulation_tools.py`, `server/manual_tools.py`; descriptions come from docstrings (`server/schema.py`) |
| Change request validation | `requests/setup.py`, `requests/time_config.py`, `requests/coercion.py` |
| Add a case | `cases/registry.py`; staging in `cases/catalog.py` |
| Edit chemistry in input files | `chemistry/input_document.py`, `chemistry/pflotran.py`, `chemistry/crunchflow.py`, `chemistry/patch.py`; limits in `chemistry/value_limits.py` |
| Assemble a system from a database | `assembly/pflotran_db.py`, `assembly/reaction_graph.py`, `assembly/assemble_spec.py`, `assembly/render_pflotran.py`; tools: `assembly/db_search.py`, `assembly/system_registry.py`; DESIGN.md §5 |
| Change what a response contains | `response/contract.py`; per-engine output in `response/engine_output_support.py`; warnings in `response/state_validity.py` |
| Units and rounding | `utils/units.py`, `utils/numerics.py` |
| Session lifecycle, run artifacts | `simulation/sessions.py`, `simulation/engine_client.py`; atomic writes in `utils/artifacts.py` |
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
They stay as they are because the eval scorer and clients read them. Python internals and the
engine process wire (DESIGN.md §2) use the Alquimia names. Keys not listed match Alquimia
(`water_density`, `aqueous_pressure`, `condition_name`, `porosity`, `temperature`, `volume`,
`saturation`, `pH`, `mineral_volume_fraction`, `mineral_saturation_index`,
`gas_partial_pressure`, `aqueous_kinetic_rate`, the functionality flags) or have no Alquimia
counterpart (`time`, `dt`, `steps`, `total_steps`, `session_id`).

| Client key | Alquimia name | Where |
|---|---|---|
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
