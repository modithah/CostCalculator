"""SciPy cache model vs. the prototype's GEKKO solver (see tests/golden/*.py for provenance)."""

import json

import pytest

from docdesign.cost.cache import CollectionSpec, IndexSpec, miss_rates
from tests.conftest import GOLDEN


def _cols(case):
    return [
        CollectionSpec(
            c["name"], c["doc_size"], c["count"], c["freq"], [IndexSpec(**i) for i in c["indexes"]]
        )
        for c in case["collections"]
    ]


def test_matches_prototype_solve_py():
    case = json.loads((GOLDEN / "solver_rubis.json").read_text())
    got = miss_rates(_cols(case), case["memory"])
    assert got.keys() == case["expected"].keys()
    for k, v in case["expected"].items():
        assert got[k] == pytest.approx(v, abs=1e-6), k


@pytest.mark.parametrize("i", range(12))
def test_matches_gekko_on_random_inputs(i):
    case = json.loads((GOLDEN / "solver_random.json").read_text())[i]
    got = miss_rates(_cols(case), case["memory"])
    expected = case["expected"]
    if all(0 <= v <= 1 for v in expected.values()):
        for k, v in expected.items():
            assert got[k] == pytest.approx(v, abs=1e-6), k
    else:
        # GEKKO returns impossible values (miss rates < 0) when everything fits in memory;
        # the SciPy model reports no misses instead.
        assert all(v == 0.0 for v in got.values())
