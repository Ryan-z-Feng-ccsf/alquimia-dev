"""Engine-independent units exchanged with the model, and the conversions they need.

Engine-specific input syntax (e.g. PFLOTRAN's cm^2/cm^3 or CrunchFlow's mmol/kg)
stays with each engine's reader in the chemistry package.
"""

# Shared unit strings, written once.
MOLARITY = "mol/L water"  # Alquimia's state unit for total_mobile
MINERAL_VOLUME_FRACTION = "m^3 mineral/m^3 bulk"

# Units of an aqueous constraint's value, keyed by constraint type ("free" is the
# PFLOTRAN F constraint, not the free-ion output of get_speciation).
CONSTRAINT_UNITS = {
    # Aqueous concentrations (molarity), matching Alquimia's total_mobile.
    # CrunchFlow's mol/kg is converted with molar_to_molal_factor.
    "total": MOLARITY,                # Total dissolved concentration of a component
    "free": MOLARITY,                 # Free (uncomplexed) primary species concentration
    "log": MOLARITY,                  # Logarithmic concentration value

    # Master variables and thermodynamic activities (Standard scales)
    "pH": "pH",                       # Negative base-10 log of Hydrogen ion activity
    "pe": "pe",                       # Negative base-10 log of electron activity (redox)
    "activity": "activity",           # Thermodynamic activity of an aqueous species

    # Gas phase
    "gas": "bar",                     # Gas partial pressure
}

# Units of the mineral fields and rate constants in get_chemistry and setup's
# request.chemistry (Alquimia's mineral_volume_fraction,
# mineral_specific_surface_area and mineral_rate_cnst).
MINERAL_UNITS = {
    "volume_fraction": MINERAL_VOLUME_FRACTION,  # Volume of mineral per unit of total bulk volume
    "surface_area": "m^2 mineral/m^3 bulk",      # Mineral specific surface area per unit of bulk volume
    "rates": "mol/m^2/s",                        # Kinetic rate constant per unit of mineral surface area
}

# The units get_chemistry sends: both tables in one map.
CHEMISTRY_UNITS = {**CONSTRAINT_UNITS, **MINERAL_UNITS}

# Units of every field in setup, react and get_speciation responses.
RESPONSE_UNITS = {
    "temperature": "degC",
    "water_density": "kg/m^3",
    "aqueous_pressure": "Pa",
    "volume": "m^3",
    "time": "s",
    "dt": "s",
    "aqueous_total": MOLARITY,
    "immobile_total": "mol/m^3 bulk",
    "mineral_volume_fraction": MINERAL_VOLUME_FRACTION,
    "mineral_saturation_index": "log10(Q/K); negative undersaturated, positive supersaturated",
    "mineral_rate": "mol/s/m^3 bulk; negative dissolution, positive precipitation",
    "gas_partial_pressure": "bar",
    # get_speciation only
    "free_ion_concentration": "mol/kg water",
    "activity_coefficient": "dimensionless",
}


def molar_to_molal_factor(water_density: float) -> float:
    """Factor converting mol/L water to mol/kg water.

    Args:
        water_density: Water density in kg/m^3.

    Returns:
        1000 / water_density, i.e. the litres per kilogram of water.
    """
    return 1000.0 / water_density
