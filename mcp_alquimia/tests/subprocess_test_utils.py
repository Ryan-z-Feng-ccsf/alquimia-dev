"""Run the original batch_chem driver and compare its output with subprocess results."""

import ast
import configparser
import subprocess

import pytest


def run_original_driver(engine_case, repository, executable, run_dir):
    """Run an independently staged batch_chem baseline and parse its literal output.

    Args:
        engine_case: EngineCase describing the benchmark.
        repository: Checkout supplying benchmark assets and configs.
        executable: Precompiled batch_chem executable.
        run_dir: New directory for staged inputs, output, and driver.log.

    Returns:
        dict: Original-driver history parsed without executing generated Python.

    Raises:
        subprocess.SubprocessError: The driver fails or exceeds 60 seconds.
        OSError: Staging, launching, or reading output fails.
    """
    setup = engine_case.prepare(repository, run_dir)
    # Config Parse (INI/.cfg)
    config = configparser.ConfigParser()
    config.read(repository / "benchmarks/batch_chem" / engine_case.config_name)
    config["chemistry"]["input_file"] = setup["input_file"]
    # The driver must see the same physical state and time stepping as the engine process
    config["simulation"]["timestep"] = repr(engine_case.spec.dt)
    config["simulation"]["max_steps"] = str(engine_case.spec.max_steps)
    # BatchChemDriver config key and setup key
    for section, keys in (("state", (("density", "water_density"), ("porosity", "porosity"),
                                     ("temperature", "temperature"),
                                     ("pressure", "aqueous_pressure"))),
                          ("material", (("volume", "volume"), ("saturation", "saturation")))):
        for config_key, setup_key in keys:
            config[section][config_key] = repr(setup[setup_key])
    config["output"] = {"type": "python", "filename": "batch_chem_output.py"}
    # Write the config file
    with (run_dir / "batch_chem.cfg").open("w") as stream:
        config.write(stream)
    # Run the original driver
    with (run_dir / "batch_chem_driver.log").open("w") as log:
        subprocess.run([str(executable), "batch_chem.cfg"],
                       cwd=run_dir,
                       stdout=log,
                       stderr=subprocess.STDOUT,
                       timeout=60,
                       check=True)
    # Parse literal output without executing generate Python
    return ast.literal_eval(ast.parse((run_dir / "batch_chem_output.py").read_text()).body[0].value)


def assert_history_matches_driver(result, baseline):
    """Compare native histories and available final pH with driver precision.

    Args:
        result: Subprocess result containing history and species metadata.
        baseline: Parsed original-driver output, rounded to seven significant digits.

    Raises:
        AssertionError: Times, species histories, or final pH differ.
    """
    history = result["history"]
    assert [row["time"] for row in history] == baseline["time"]
    for field, names, key in [
        ("total_mobile", result["metadata"]["primary_names"], "total_mobile"),
        ("total_immobile", range(len(history[0]["total_immobile"])), "total_immobile"),
        ("mineral_volume_fraction", result["metadata"]["mineral_names"], "mineral_volume_fractions"),
    ]:
        for index, name in enumerate(names):
            assert [row[field][index] for row in history] == pytest.approx(
                baseline[f"{key}[{name}]"], rel=1e-6, abs=1e-14), (field, name)
    if history[-1]["pH"] is not None:
        # The original driver repeats final pH in every history row.
        assert history[-1]["pH"] == pytest.approx(baseline["pH"][-1], rel=1e-6, abs=1e-14)
