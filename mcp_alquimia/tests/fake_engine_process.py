"""Stand-in for the native engine process, for MCP tests without compiled engines."""

import time

from mcp_alquimia.simulation.engine_client import EngineProcessError


class FakeEngineProcess:
    """Small stateful stand-in used to probe ownership and concurrent requests."""

    instances = []
    fail_operation = None

    def __init__(self, executable, run_dir, timeout):
        """Record the run directory and start with no time, steps or setup."""
        self.run_dir = run_dir
        self.closed = False
        self.time = 0
        self.steps = 0
        self.setup_arguments = None
        self.instances.append(self)

    def request(self, operation, **parameters):
        """Return a snapshot or a deliberate engine failure."""
        if operation == "setup":
            self.setup_arguments = parameters
        if self.fail_operation == operation:
            raise EngineProcessError(f"{operation} failed; log: {self.run_dir}/engine_output.log")
        if operation == "setup":
            return {"primary_names": ["H"], "mineral_names": [], "gas_names": [],
                    "aqueous_kinetic_names": []}
        if operation == "react":
            previous = self.time
            time.sleep(0.01)
            self.time = previous + parameters["dt"] * parameters["max_steps"]
            self.steps += parameters["max_steps"]
        return {
            "time": self.time,
            "total_steps": self.steps,
            "total_mobile": [1.0],
            "pH": 7.0,
            "primary_free_ion_concentration": [0.5],
            "primary_activity_coeff": [0.9],
        }

    def close(self):
        """Record that this process was reaped."""
        self.closed = True
