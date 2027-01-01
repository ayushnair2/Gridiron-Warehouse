"""The tests must run on the package versions that production installs."""

from importlib.metadata import version
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("file", ["requirements.txt", "dashboard/requirements.txt"])
def test_installed_versions_are_the_pinned_ones(file):
    pins = [Requirement(line) for line in (ROOT / file).read_text().splitlines() if line.strip() and not line.startswith("#")]
    assert len(pins) >= 6 and all(str(p.specifier).startswith("==") for p in pins)
    assert {p.name: version(p.name) for p in pins} == {p.name: str(p.specifier)[2:] for p in pins}
