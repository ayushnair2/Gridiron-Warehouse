"""Entry point for the public deployment: app.py reading the weekly snapshot.

Pins the data source before anything imports warehouse.py, so the hosted app never
loads the Snowflake connector and needs no secrets or settings of its own.
"""

import os
import runpy
from pathlib import Path

os.environ["GRIDIRON_DATA_SOURCE"] = "snapshot"
runpy.run_path(str(Path(__file__).with_name("app.py")), run_name="__main__")
