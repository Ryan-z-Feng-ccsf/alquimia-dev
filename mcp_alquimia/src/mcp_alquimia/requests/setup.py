"""Typed, validated overrides an agent may send with a setup request."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from .coercion import lenient_float, strip_name_quotes

# Ranges mirror the native checks in engine_process/alquimia_engine_process_helpers.c,
# so a bad request is rejected before any process starts. Temperature is stricter:
# the thermodynamic databases tabulate log K only from 0 to 300 degC.
WaterDensity = Annotated[lenient_float(gt=0), Field(description="Water density in kg/m^3.")]
Porosity = Annotated[
    lenient_float(gt=0, le=1), Field(description="Porosity, dimensionless, in (0, 1].")]
Temperature = Annotated[
    lenient_float(ge=0, le=300),
    Field(description="Temperature in degrees Celsius, in the databases' 0-300 range.")]
AqueousPressure = Annotated[lenient_float(gt=0), Field(description="Aqueous pressure in Pa.")]
Volume = Annotated[lenient_float(gt=0), Field(description="Material volume in m^3.")]
Saturation = Annotated[
    lenient_float(gt=0, le=1), Field(description="Water saturation, dimensionless, in (0, 1].")]
ConditionName = Annotated[
    str,
    Field(
        min_length=1,
        max_length=255,
        description="Name of an initial condition defined in the case's input file."),
]

# Tool parameters are described by each tool's docstring Args (server.schema)
Engine = Literal["PFloTran", "CrunchFlow"]
Name = Annotated[str, BeforeValidator(strip_name_quotes), Field(min_length=1, max_length=64)]
Finite = lenient_float()

# Settings outside these ranges run, with a warning in the setup response.
BOILING_POINT = 100.0  # degC; the engines do not check water's phase at any pressure
TYPICAL_DENSITY = (950.0, 1100.0)  # kg/m^3, dilute water to moderate brine


class MineralChange(BaseModel):
    """New values for one mineral; omitted fields keep their current values."""

    model_config = ConfigDict(extra="forbid", strict=True)

    volume_fraction: Annotated[lenient_float(ge=0, le=1), Field(
        description="Mineral volume fraction, m^3 mineral/m^3 bulk.")] | None = None
    surface_area: Annotated[lenient_float(ge=0), Field(
        description="Bulk reactive surface area, m^2 mineral/m^3 bulk.")] | None = None


class ChemistryRequest(BaseModel):
    """Initial-condition and rate changes; get_chemistry gives the names, values and units.

    Changes are written into the staged input. Values use engine-independent units
    and are converted to each engine's input units, so one request means the same
    on every engine. A constraint's type is never changed.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    aqueous: dict[Name, Finite] = Field(
        default_factory=dict,
        description="Species to new constraint value, in the units get_chemistry reports for "
                    "its constraint: mol/L water (total, free), pH, or bar (gas). Values "
                    "outside get_chemistry's limits are rejected; atypical ones return "
                    "warnings.")
    minerals: dict[Name, MineralChange] = Field(default_factory=dict)
    rates: dict[Name, lenient_float(gt=0)] = Field(
        default_factory=dict,
        description="Mineral to kinetic rate constant in mol/m^2/s (not log10).")

    @field_validator("aqueous", "minerals", "rates", mode="before")
    @classmethod
    def reject_duplicate_names(cls, value: Any) -> Any:
        """Reject keys that name the same entry once quotes are stripped (Ca++ and `Ca++`)."""
        if isinstance(value, dict):
            seen = {}
            for key in value:
                name = strip_name_quotes(key)
                if name in seen:
                    raise ValueError(f"{seen[name]!r} and {key!r} name the same entry {name!r}")
                seen[name] = key
        return value


class SetupRequest(BaseModel):
    """Session settings; omitted fields keep the defaults shown.

    The physical defaults suit a batch benchmark and are the same for every case.
    The input file and engine are deliberately not fields, so a request can never
    point the engine at another file. Time stepping (dt, max_steps) belongs to
    TimeConfigRequest, sent with react. Numbers may arrive as numeric strings
    ("1e-10", "1.d-5"); unknown fields, booleans, non-numeric strings such as
    "3600 s", and non-finite or out-of-range values are rejected.
    """

    # Reject unknown fields and disable automatic type conversion
    model_config = ConfigDict(extra="forbid", strict=True)

    water_density: WaterDensity = 997.16
    porosity: Porosity = 0.5
    temperature: Temperature = 25.0
    aqueous_pressure: AqueousPressure = 101325.0
    volume: Volume = 1.0
    saturation: Saturation = 1.0
    # TODO: future extension (API)
    condition_name: ConditionName | None = None
    chemistry: ChemistryRequest | None = None

    def physical(self) -> dict[str, float]:
        """The six physical settings sent to the engine, defaults included."""
        return self.model_dump(exclude={"condition_name", "chemistry"})

    def physical_warnings(self) -> list[str]:
        """Warnings for the requested physical settings that are allowed but atypical."""
        warnings = []
        if self.temperature > BOILING_POINT:
            warnings.append(
                f"temperature {self.temperature:g} degC is above {BOILING_POINT:g} degC; the "
                "engines treat water as liquid and do not check boiling.")
        low, high = TYPICAL_DENSITY
        if not low <= self.water_density <= high:
            warnings.append(
                f"water_density {self.water_density:g} kg/m^3 is outside the typical "
                f"{low:g}-{high:g} of water and brines; concentrations are converted with it.")
        return warnings

    def functionality_warning(self, functionality: dict[str, bool]) -> list[str]:
        """Warnings for physical settings the client set that the engine declares it ignores.

        Args:
            functionality: The engine's Alquimia functionality flags from setup.
        """
        warnings = []
        for setting, flag, value in (
            ("temperature", "temperature_dependent", f"{self.temperature:g} degC"),
            ("aqueous_pressure", "pressure_dependent", f"{self.aqueous_pressure:g} Pa"),
        ):
            if setting in self.model_fields_set and functionality.get(flag) is False:
                warnings.append(
                    f"{setting} {value} is recorded, but this engine and input declare "
                    f"{flag} false, so the chemistry ignores it."
                )
        return warnings
