# Alquimia known issues

Behaviour of this MCP server and the engine interfaces behind it that is a defect, or that
gives unexpected results, measured against what the Alquimia API defines. Settings an engine
declares it ignores (`temperature_dependent`, `pressure_dependent`, `porosity_update` false) are
API behaviour and are described in `engine_functionality.md`. Each issue names the symptom, the
engines affected, the cause with source references, and a workaround. Paths: `IF-P` is
`alquimia/pflotran_alquimia_interface.F90`, `IF-C` is `alquimia/crunch_alquimia_interface.F90`,
`helpers.c` is `mcp_alquimia/engine_process/alquimia_engine_process_helpers.c`. PFLOTRAN
sources are under `build/install/include/pflotran/`, CrunchFlow sources under
`build/external/crunchflow/src/crunchflow/source/`.

## Interface behaviour that differs from the Alquimia API

The settings an engine declares it ignores are documented in `engine_functionality.md`, not
here. The issues below are where an engine interface does not do what the API defines; the MCP
works around each one.

### Setup temperature is replaced when the initial condition is processed

The API leaves temperature to the host, but `ProcessCondition` overwrites `state.temperature`
and water density. PFLOTRAN's `ReactionPrintConstraint` (IF-P:1399) sets the 25 °C reference
temperature and reference density in NULL flow mode (`reaction.F90:2189-2195`), and they are
copied back to the state (IF-P:1781-1783). CrunchFlow uses the input condition's `temperature`
(IF-C:1555, 1781) and copies it back (IF-C:2508-2509). The MCP restores the setup temperature
after initialization and after every step (`helpers.c:198-199`), so reaction steps use the
requested temperature. The CrunchFlow initial condition is still equilibrated at the input
condition's temperature (25 °C in every case), so with a different setup temperature the
initial state and the steps are at different temperatures.

### PFLOTRAN returns an unassigned porosity

With `porosity_update` false the engine should leave porosity alone, but PFLOTRAN's
`ProcessCondition` and `ReactionStepOperatorSplit` pass an uninitialized local `porosity`
(IF-P:374, 504) to `CopyAuxVarsToAlquimia`, which writes it into `state.porosity` (IF-P:1785).
This is why the MCP resets porosity to the setup value after every step (`helpers.c:198`).

### CrunchFlow reports porosity_update true for constant-porosity inputs

The interface reports `porosity_update` false only for `jpor = -1` (`fix_porosity`,
IF-C:1355-1359). CrunchFlow also keeps porosity constant for `jpor = 0` (`porosity_update false`
without `fix_porosity`) and `jpor = 2` (porosity read from a file without update)
(`StartTope.F90:3041-3061`, `mineral_update.F90:387`), yet the flag says true. No current case
input is affected: all set `fix_porosity`.

### Mineral rates follow temperature when temperature_dependent is false

Both engines apply the Arrhenius factor to mineral rates at the current temperature even when
they run isothermally (PFLOTRAN `reaction_mineral.F90:850-866`, CrunchFlow
`reactionTope.F90:315-318`). A case with a mineral activation energy would therefore respond
to temperature through its rates while reporting `temperature_dependent: false`, with log K held
at 25 °C. No current case sets an activation energy.

## Failures that end a session

### A step that does not converge ends the session and loses that react call

Engines: PFLOTRAN and CrunchFlow. The MCP stops at the first non-converged step
(`helpers.c:465-473`) and the Python session manager drops the session on any error
(`SessionManager._request` in `mcp_alquimia/src/mcp_alquimia/simulation/sessions.py`). Steps completed earlier in the
same `react` call are not returned. The MCP does not cut dt or retry.

- PFLOTRAN halves dt internally up to 10 times (`reaction_aux.F90:427`), then calls Fortran
  `stop` because `stop_on_rreact_failure` defaults to true (`reaction.F90:3669`,
  `reaction_aux.F90:430`): the engine process exits. A large dt alone is usually sub-stepped
  successfully.
- CrunchFlow has no internal sub-stepping (commented out, IF-C:785-791). A failed Newton solve
  returns `converged = false` (IF-C:847-853).

Workaround: start a new session with a smaller dt or fewer `max_steps` per `react` call, and
call `react` repeatedly.

### CrunchFlow: a mineral running out is reported as "did not converge"

When a step would make a mineral volume fraction negative, CrunchFlow needs a time step cut;
the interface only prints "time step cut required" and sets no status (IF-C:858-897), so the
MCP reports "Reaction step N of M did not converge" and ends the session. Workaround: use a
smaller dt as a mineral approaches exhaustion.

### Long react calls can time out

All `max_steps` of one `react` call run as a single native request, and the server waits at
most `--timeout` seconds (default 60) for it. A timeout ends the session. Workaround: fewer
`max_steps` per call.

### Bad input aborts the engine process instead of returning an error

- PFLOTRAN: unknown constraint types or a wrong number of constraints call `PrintErrMsg`,
  which exits the process (IF-P:1463-1468, 1541-1544). An unknown constraint name returns a
  proper error (IF-P:442-445).
- CrunchFlow: Fortran `STOP` on metadata size mismatches (IF-C:1128, 1149), isotherm count
  mismatch (IF-C:2410-2414) and unsupported exchange on bulk material (IF-C:2125-2137).

The session ends with little detail; check `engine_output.log` in the session run directory.

### An invalid initial_condition fails setup

`initial_condition` is not validated at setup
(`mcp_alquimia/src/mcp_alquimia/cases/catalog.py`). The `*-ac-*` cases name an empty
`driver_ic` condition and require `initial_condition` in the setup request; use a condition
name defined in the input file (for example `initial`). PFLOTRAN then fails while setup initializes it, with
"Could not find pflotran constraint" (IF-P:440-444) and the session ends.

## Results that look wrong

### PFLOTRAN: a total at or below 1e-40 never changes (clamp floor)

PFLOTRAN raises any aqueous component total at or below 1e-40, negative ones included, to
1e-40 for the solve, then restores the initial value at the end of every step
(`reaction.F90:3616-3629, 3725-3734`). Such a total never changes:

- A reaction product initialized at 0 stays exactly 0, so the reaction appears not to happen.
- A negative total stays at its initial value. A negative H+ total is valid chemistry (alkaline
  water, because OH- and CO3-- count as negative H+), and CrunchFlow updates it, but PFLOTRAN
  freezes it. Verified on calcite-short: over 5 steps of 1 s or of 1 day, PFLOTRAN's
  H+ total stays at exactly -1.000000019880454e-05 while Ca++ rises from 1.0e-5 to 9.1e-5, so
  its pH and carbonate results are unreliable. CrunchFlow's H+ total falls from -1.00000e-5 to
  -1.00010e-5 over the 1 s steps.

On PFLOTRAN the MCP returns a warning naming each such `aqueous_total` entry. The warning is
about the freeze, not the sign. Workaround: initialize products at a small positive value such
as 1e-20 in the input constraint. For a negative H+ total there is no input workaround on
PFLOTRAN; use CrunchFlow.

### pH is null

Engines: PFLOTRAN (IF-P:660-664) and CrunchFlow (IF-C:1006-1011) report pH = -100 when H+ is
not a primary species (for example ion-exchange-valocchi and general-reaction). The MCP
returns `"pH": null` with the reason in `state.unavailable.pH`; it is not available, not an
extreme pH. ONNX reports no pH and is returned the same way.

### A state field is null

Alquimia allocates its auxiliary output zero-filled, so a field an engine never fills reads as
0, the same as a computed 0. The MCP returns such a field as `null` and gives the reason in
`state.unavailable`; a null is not available, never 0. A field the engine does fill is always
returned, 0 included. `engine_functionality.md` lists which fields each engine provides.

### What the state contains, at the end of each react call

`react` returns `time` (seconds since setup), `total_steps` and a state with `pH`,
`temperature`, `porosity`, `aqueous_total`, `immobile_total`, `mineral_volume_fraction`,
`mineral_saturation_index`, `mineral_rate` and `gas_partial_pressure`, keyed by primary
species, mineral or gas name. `get_speciation` returns the free-ion concentration and activity
coefficient of each primary species in the latest state. Not returned: secondary species
(Alquimia does not name them), surface sites and CEC. Only the final state of each `react`
call is kept. Workaround: for a time series, call `react` repeatedly with a small `max_steps`.

### Warnings about an unreliable state

`setup` and `react` return `warnings` when the state contains a value that cannot be trusted:
a PFLOTRAN total frozen at or below 1e-40 (see above), an activity coefficient at or below 0
or no free ion for a species with a positive total, or a dissolution rate for a mineral that is
absent and undersaturated. It also warns about a negative value that is impossible: an
`immobile_total`, `mineral_volume_fraction`, `gas_partial_pressure` or free-ion concentration,
or an `aqueous_total` of any component except H+, OH-, e-, O2(aq) and H2(aq). Those components
appear with negative coefficients in database reactions, so their totals can be negative in
valid chemistry. Mineral rates and saturation indices are signed by definition. Report the
warning rather than the value.

### Engine-side output limitations

- PFLOTRAN: aqueous kinetic rates are not reported (IF-P:666-671), so `aqueous_kinetic_rate`
  is null; gases are not supported (`num_gases = 0`, IF-P:1088), so `gas_partial_pressure` is
  absent; only one ion exchange site is supported, more fails at setup (IF-P:247-255). The
  saturation index is reported as Q/K, not log10 (IF-P:680-686); the MCP converts it to
  log10(Q/K), and a Q/K of 0 becomes null.
- CrunchFlow: aqueous kinetic rates are not reported (`aqueous_kinetic_rate` is null). The
  mineral saturation index is log10 for the first rate pathway only (IF-C:1029) and is -500 for
  monod or irreversible minerals (`reactionTope.F90:341-343`); the MCP returns that -500 as
  null. Activity coefficients are reported as ln(gamma) (IF-C:1041-1045); the MCP converts
  them to gamma.

### CrunchFlow time units

The MCP dt is in seconds; CrunchFlow converts it to years of 365 days (IF-C:740). The input
file's `timestep_max` and `timestep_init` are not used; only the MCP dt controls the step.

## ONNX surrogate models

- Density and volume are not inputs of any model, and porosity and saturation are used only
  for unit conversion, so overrides of them have no effect.
- dt is ignored by inference (`onnx_alquimia_interface.c:2553`) but time still advances by
  dt; repeated steps apply the same map, not a time integration.
- There is no pH and no auxiliary output (`onnx_alquimia_interface.c:2683-2700`).
- Some lsurf model features are log10 values (for example `uranium_total = -6.68` in
  `models/lsurf/lsurf_model_*_float_64.json`) although the reported units are mol/L, and the
  ex8 models can return negative immobile values. Interpret values through the model JSON's
  feature names.
