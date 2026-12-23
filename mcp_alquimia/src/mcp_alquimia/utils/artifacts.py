"""Write session and assembled-system artifacts atomically."""

import json
from pathlib import Path
from typing import Any


def write_text(path: Path, text: str) -> None:
    """Atomically replace a file, so a reader never sees it half written."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text)
    temporary.replace(path)


def write_json(path: Path, value: dict[str, Any]) -> None:
    """Atomically replace a JSON artifact, rejecting non-finite numbers.

    Raises:
        ValueError: The value holds NaN or infinity.
    """
    write_text(path, json.dumps(value, indent=2, allow_nan=False) + "\n")
