"""Entry point for the public deployment: app.py reading the weekly snapshot.

Pins the data source before anything imports warehouse.py, so the hosted app never
opens a database and needs no settings of its own. One secret is optional: a Gemini key for
Search's AI reader (ai.py), without which Search runs on its rules alone.
"""

import os
import runpy
from pathlib import Path

os.environ["GRIDIRON_DATA_SOURCE"] = "snapshot"
runpy.run_path(str(Path(__file__).with_name("app.py")), run_name="__main__")
