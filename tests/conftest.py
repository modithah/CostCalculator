from pathlib import Path

import pytest

from docdesign.model.design_io import loads
from docdesign.model.er import load_er
from docdesign.model.workload import load_workload

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture(scope="session")
def rubis():
    return load_er(DATA / "rubis.json")


@pytest.fixture(scope="session")
def rubis_wl(rubis):
    return load_workload(DATA / "workload.json", rubis)


@pytest.fixture(scope="session")
def fixture_design(rubis):
    def get(name: str):
        return loads((FIXTURES / f"{name}.json").read_text(), rubis)

    return get
