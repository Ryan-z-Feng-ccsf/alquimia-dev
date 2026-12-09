# Alquimia engine functionality

At setup, each Alquimia engine reports which physical settings its chemistry responds to, through
the `AlquimiaEngineFunctionality` struct (`alquimia/alquimia_containers.h`). This is part of the
Alquimia API, not a defect: a setting the engine declares it ignores is recorded but does not
change the chemistry. The MCP server shows a flag in `state` only when it is false, next to the
setting it qualifies. A flag that is absent is true. `setup` also returns a warning when the
request changed a setting whose flag is false.

| Flag | Shown when false as | Setting it qualifies |
|---|---|---|
| `temperature_dependent` | `"temperature_dependent": false` after `temperature` | setup `temperature` |
| `pressure_dependent` | `"pressure_dependent": false` after `temperature` | setup `pressure` |
| `porosity_update` | `"porosity_update": false` after `porosity` | the reported `porosity` |

A true flag says the engine can respond to the setting, not that every case will. For example,
general-reaction on CrunchFlow is temperature dependent but gives identical results at 15 and
25 °C, because none of its reactions have a temperature-dependent log K or an activation energy.

## temperature_dependent false: temperature has no effect

- PFLOTRAN: false unless the input has a `NONISOTHERMAL` card
  (`alquimia/pflotran_alquimia_interface.F90:1052`). No case input has the card, so every
  PFLOTRAN case reports false and its log K values stay at 25 °C.
- CrunchFlow: false only when the input sets `RunIsothermal true` in the `TEMPERATURE` block
  (`alquimia/crunch_alquimia_interface.F90:1349`). CrunchFlow reads the keyword only from that
  block (`StartTope.F90:1791`). The calcite-short, general-reaction, ion-exchange-valocchi,
  isotherms and surface-complexation-2 inputs set it in `RUNTIME`, where it is ignored, so every
  CrunchFlow case reports true and evaluates log K from the database temperature fit. Verified
  2026-12-02: calcite-short after 20 steps gives pH 9.904 at 25 °C and 10.130 at 15 °C.
- ONNX: true only when the model takes temperature as an input.

The returned `temperature` is always the requested value, whatever the flag says.

## pressure_dependent false: pressure has no effect

Both PFLOTRAN and CrunchFlow always report false, so setup's `pressure` is recorded but not used.
`volume` is not used by either engine's batch chemistry either. ONNX reports true only when the
model takes pressure as an input.

## porosity_update false: porosity stays at the setup value

The engine does not change porosity as minerals dissolve or precipitate. Every current case
reports false: the CrunchFlow inputs set `fix_porosity`, and no PFLOTRAN input enables porosity
update. The MCP holds `porosity` at the setup value after initialization and after every step,
so the reported porosity is always the setup value. Mineral volume fractions still change.

## Auxiliary output: which fields each engine provides

Besides totals, the API's `AlquimiaAuxiliaryOutputData` carries mineral saturation indices and
rates, gas partial pressures, aqueous kinetic rates, and free-ion concentrations and activity
coefficients. Its vectors are allocated zero-filled, so a field an engine never fills reads as
0. The MCP therefore returns a field the engine does not provide as `null` with the reason in
`state.unavailable`, and always returns a field it does provide, 0 included.

| Field | PFLOTRAN | CrunchFlow | ONNX |
|---|---|---|---|
| `pH` | yes, null without H+ | yes, null without H+ | null |
| `mineral_saturation_index` (log10(Q/K)) | yes (converted from Q/K) | yes (null for monod or irreversible minerals) | null |
| `mineral_rate` (mol/s/m^3 bulk) | yes | yes | null |
| `gas_partial_pressure` (bar) | no gases declared, field absent | yes | null |
| `aqueous_kinetic_rate` | null | null | null |
| `free_ion_concentration` (mol/kg water, `get_speciation`) | yes, immobile species left out | yes | null |
| `activity_coefficient` (`get_speciation`) | yes, immobile species left out | yes (converted from ln) | null |

The two engines agree once converted: calcite-vf after one day gives a calcite saturation index
of -6.41 and a rate of -1e-7 mol/s/m^3 bulk on both. A negative rate is
dissolution, a positive one precipitation.

## Hands-off mode: rate constants, Kd, CEC and site densities come from the input

The MCP sets up every engine in Alquimia's hands-off mode: the engine takes mineral and aqueous
rate constants, isotherm Kd (and Langmuir/Freundlich parameters), cation exchange capacity and
surface site densities from its input and database files, not from the client. Mineral rate
constants can still be changed through `setup`'s `chemistry.rates`, which edits the staged input.
The other parameters cannot be changed through the MCP.
