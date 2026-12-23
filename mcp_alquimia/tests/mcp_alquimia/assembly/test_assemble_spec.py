"""Assembly and validation of chemical systems by assembly.assemble_spec."""

from pydantic import ValidationError
import pytest

from mcp_alquimia.assembly.assemble_spec import SystemRequest, build_spec
from mcp_alquimia.assembly.pflotran_db import DEFAULT_DATABASE

from shared_test_data import CALCITE_SHORT_ASSEMBLY, calcite_short_request

CALCITE = {"rate_constant": 1e-9, "volume_fraction": 0.2, "surface_area": 100.0}
MISSING_FIELD_HINTS = {
    "rate_constant": "minerals.Calcite.rate_constant: missing. Allowed > 0 mol/m^2/s, typical <= "
    "0.001; e.g. calcite-short uses 1e-9.",
    "volume_fraction": "minerals.Calcite.volume_fraction: missing. Allowed (0, 1] m^3 mineral/m^3 "
    "bulk, typical [0.001, 0.5]; e.g. calcite-short uses 0.2.",
    "surface_area": "minerals.Calcite.surface_area: missing. Allowed > 0 m^2/m^3, typical "
    "[1, 100000]; e.g. calcite-short uses 100.",
}


def rejection(request: SystemRequest) -> str:
    """The message build_spec rejects a request with."""
    with pytest.raises(ValueError) as error:
        build_spec(request)
    return str(error.value)


def test_calcite_request_builds_calcite_short_system():
    """The calcite-short request gives its primaries, complexes and mineral."""
    spec = build_spec(calcite_short_request())

    assert spec.primaries == ["Ca++", "H+", "HCO3-"], (
        "basis without H2O, database order"
    )
    assert set(spec.secondaries) == {
        "OH-",
        "CO3--",
        "CO2(aq)",
        "CaOH+",
        "CaHCO3+",
        "CaCO3(aq)",
    }, "calcite-short complexes"
    assert list(spec.minerals) == ["Calcite"] and spec.gases == [], (
        "only requested phases"
    )
    assert spec.database == DEFAULT_DATABASE and spec.isothermal, (
        "packaged database at 25 degC"
    )
    assert (spec.dropped, spec.warnings) == ([], []), "nothing dropped or atypical"


def test_unknown_names_are_rejected():
    """Rule 1: primaries, minerals and gases must exist with that role."""
    message = rejection(
        calcite_short_request(
            primaries={
                **CALCITE_SHORT_ASSEMBLY["primaries"],
                "Xx+": {"type": "T", "value": 1e-5},
                "OH-": {"type": "T", "value": 1e-5},
                "H2O": {"type": "T", "value": 1.0},
            },
            minerals={"Calcite": CALCITE, "Unobtainium": CALCITE},
            gases=["Calcite"],
        )
    )

    assert "primaries.Xx+: not a primary species of hanford.dat." in message, (
        "unknown primary"
    )
    assert (
        "primaries.OH-: not a primary species of hanford.dat; it is a secondary"
        in message
    ), "complexes are formed automatically"
    assert "primaries.H2O: H2O is always present" in message, "water is implicit"
    assert "minerals.Unobtainium: not a mineral of hanford.dat." in message, (
        "unknown mineral"
    )
    assert "gases.Calcite: not a gas of hanford.dat." in message, "wrong role"


def test_ignored_database_entry_is_rejected_with_its_alternative():
    """Rule 1: a starred entry is named with the unstarred one to use."""
    message = rejection(
        calcite_short_request(minerals={"Calcite": CALCITE, "Halite*": CALCITE})
    )

    assert (
        "minerals.Halite*: not used by assembly: alternative database entry; use Halite."
        in (message)
    ), "the parser's reason"
    assert "Halite*: not a mineral" not in message, "one message per name"


def test_redox_primary_requires_redox():
    """Rule 1: O2(aq) is only a primary with redox on."""
    message = rejection(
        calcite_short_request(
            primaries={
                **CALCITE_SHORT_ASSEMBLY["primaries"],
                "O2(aq)": {"type": "T", "value": 1e-4},
            }
        )
    )

    assert (
        "primaries.O2(aq): O2(aq) is the redox primary; set redox=true." in message
    ), "redox switch"


def test_gas_that_needs_redox_is_rejected_with_the_switch():
    """Rule 2: O2(g) cannot form without O2(aq)."""
    message = rejection(calcite_short_request(gases=["O2(g)"]))

    assert "gases.O2(g): not available: needs O2(aq); set redox=true." in message, (
        "redox hint"
    )


def test_mineral_without_data_at_temperature_is_rejected_with_reason():
    """Rule 2: a mineral lacking log K at a database point is unavailable off 25 degC."""
    message = rejection(
        calcite_short_request(
            minerals={"Calcite": CALCITE, "Monohydrocalcite": CALCITE}, temperature=60.0
        )
    )

    assert (
        "minerals.Monohydrocalcite: not available: no log K at 250, 300 degC."
        in message
    ), "the temperature reason"


def test_back_traced_primary_without_constraint_is_named():
    """Rule 2: Pyrite cannot form until its traced primaries HS- and SO4-- are listed."""
    message = rejection(calcite_short_request(minerals={"Pyrite": CALCITE}))

    assert (
        "minerals.Pyrite: needs HS-; add primaries.HS- with a constraint." in message
    ), "HS-"
    assert (
        "minerals.Pyrite: needs SO4--; add primaries.SO4-- with a constraint."
        in message
    ), "SO4--"


def test_proton_and_redox_primary_need_constraints():
    """Rule 3: H+ always, and O2(aq) with redox on, need a constraint."""
    message = rejection(
        SystemRequest.model_validate(
            {"primaries": {"Fe++": {"type": "T", "value": 1e-5}}, "redox": True}
        )
    )

    assert (
        "primaries.H+: missing; it needs a constraint, e.g. P (pH) or T (total)"
        in message
    ), "H+"
    assert (
        "primaries.O2(aq): missing; it needs a constraint, e.g. T or G O2(g), because redox is on"
        in message
    ), "O2(aq)"


def test_more_than_one_charge_balance_is_rejected():
    """Rule 4: at most one Z constraint."""
    message = rejection(
        calcite_short_request(
            primaries={
                "HCO3-": {"type": "Z", "value": 1e-5},
                "Ca++": {"type": "Z", "value": 1e-5},
                "H+": {"type": "P", "value": 7.0},
            }
        )
    )

    assert (
        "primaries: at most one Z (charge balance) constraint; got HCO3-, Ca++."
        in message
    ), "two Z"


def test_constraint_partners_must_be_requested():
    """Rule 5: M and G name a requested mineral or gas; other types take none."""
    message = rejection(
        calcite_short_request(
            primaries={
                "HCO3-": {"type": "G", "value": 1e-3, "partner": "CO2(g)"},
                "Ca++": {"type": "M", "value": 1e-5},
                "H+": {"type": "P", "value": 7.0, "partner": "Calcite"},
            }
        )
    )

    assert "primaries.HCO3-.partner: CO2(g) must also be in gases." in message, (
        "unrequested gas"
    )
    assert (
        "primaries.Ca++.partner: missing; a M constraint needs a partner from minerals."
        in message
    ), "missing partner"
    assert "primaries.H+.partner: a P constraint takes no partner." in message, (
        "partner on P"
    )


@pytest.mark.parametrize("field", list(MISSING_FIELD_HINTS))
def test_missing_mineral_field_is_rejected_with_range_hint(field):
    """Rule 6: each missing kinetic input names its range and the calcite-short value."""
    mineral = {key: value for key, value in CALCITE.items() if key != field}

    message = rejection(calcite_short_request(minerals={"Calcite": mineral}))

    assert MISSING_FIELD_HINTS[field] in message, f"hint for {field}"


def test_invalid_mineral_values_are_rejected_and_atypical_ones_warned():
    """Rule 6: values outside the allowed range fail; outside the typical range warn."""
    message = rejection(
        calcite_short_request(
            minerals={
                "Calcite": {
                    "rate_constant": -1.0,
                    "volume_fraction": 1.5,
                    "surface_area": 0.0,
                }
            }
        )
    )
    spec = build_spec(
        calcite_short_request(
            minerals={
                "Calcite": {
                    "rate_constant": 1e-2,
                    "volume_fraction": 0.0001,
                    "surface_area": 1e6,
                }
            }
        )
    )

    for field in ("rate_constant: -1", "volume_fraction: 1.5", "surface_area: 0"):
        assert f"minerals.Calcite.{field} is invalid." in message, field
    assert len(spec.warnings) == 3, "one warning per atypical field"


def test_mineral_volume_is_left_to_setup_which_owns_porosity():
    """Volume fractions are not checked against a porosity here; setup checks them."""
    spec = build_spec(
        calcite_short_request(
            minerals={
                "Calcite": {**CALCITE, "volume_fraction": 0.3},
                "Aragonite": {**CALCITE, "volume_fraction": 0.3},
            }
        )
    )

    assert set(spec.minerals) == {"Calcite", "Aragonite"}, "0.6 of solids is assembled"


def test_database_is_a_packaged_name_never_a_path():
    """A client can name only a packaged database, so it cannot point at another file."""
    with pytest.raises(ValidationError):
        calcite_short_request(database="/etc/passwd")

    assert calcite_short_request().database == "hanford", "hanford.dat is the default"


def test_constraint_values_use_setup_limits():
    """Rule 7: pH and concentrations go through CONSTRAINT_LIMITS."""
    message = rejection(
        calcite_short_request(
            primaries={
                "HCO3-": {"type": "T", "value": 1e-5},
                "Ca++": {"type": "T", "value": -1.0},
                "H+": {"type": "P", "value": 19.0},
            }
        )
    )
    spec = build_spec(
        calcite_short_request(
            primaries={
                "HCO3-": {"type": "T", "value": 2.0},
                "Ca++": {"type": "T", "value": 1e-5},
                "H+": {"type": "P", "value": 7.0},
            }
        )
    )

    assert (
        "primaries.H+.value: H+ (pH constraint) 19 is outside the allowed range [0, 14]"
        in message
    ), "pH"
    assert "primaries.Ca++.value: Ca++ (total constraint) -1 is outside" in message, (
        "negative total"
    )
    assert "HCO3-" not in message, "HCO3- not in error"
    assert any("HCO3- (total constraint) 2" in warning for warning in spec.warnings), (
        "a concentration above 1 mol/L warns"
    )


def test_all_errors_are_reported_together():
    """Every rule's error comes in one ValueError."""
    message = rejection(
        SystemRequest.model_validate(
            {
                "primaries": {"Ca++": {"type": "T", "value": -1.0}},
                "minerals": {"Calcite": {}},
            }
        )
    )

    assert message.count("\n- ") == 6, "H+, HCO3-, total and three mineral fields"


def test_temperature_above_boiling_warns_and_runs_nonisothermal():
    """Above 100 degC the spec warns like setup; any temperature but 25 is nonisothermal."""
    spec = build_spec(calcite_short_request(temperature=150.0))

    assert not spec.isothermal, "150 degC is nonisothermal"
    assert any("above 100 degC" in warning for warning in spec.warnings), (
        "boiling warning"
    )
    assert (
        "CaOH+",
        "no log K at 0, 60, 100, 150, 200, 250, 300 degC",
    ) in spec.dropped, "dropped complexes are reported"


def test_temperature_above_database_range_is_rejected():
    """The request reuses setup's 0-300 degC temperature range."""
    with pytest.raises(ValidationError):
        calcite_short_request(temperature=350.0)


def test_redox_system_lists_intermediate_gas():
    """With redox on, Fe+++ is a secondary and O2(g), which it goes through, a gas."""
    spec = build_spec(
        SystemRequest.model_validate(
            {
                "primaries": {
                    "Fe++": {"type": "T", "value": 1e-5},
                    "H+": {"type": "P", "value": 7.0},
                    "O2(aq)": {"type": "T", "value": 1e-4},
                },
                "redox": True,
            }
        )
    )

    assert spec.primaries == ["Fe++", "H+", "O2(aq)"], "O2(aq) joins the basis"
    assert "Fe+++" in spec.secondaries, "Fe+++ is formed"
    assert spec.gases == ["O2(g)"], "PFLOTRAN needs the intermediate listed"
    assert not [name for name in spec.secondaries if name.endswith("*")], (
        "no starred alternative such as O2(aq)*"
    )
