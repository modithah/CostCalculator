import pytest

from docdesign.model.er import er_from_dict
from docdesign.model.workload import workload_from_dict


def test_rubis_entities(rubis):
    assert rubis.entity_ids == ("U_ID", "B_ID", "C_ID", "R_ID", "P_ID")
    assert rubis.entity("U_ID").label == "USER"
    assert rubis.entity("U_ID").count == 500_000
    assert rubis.attributes_of("R_ID") == {"R_NAME"}
    assert rubis.owner["C_TEXT"] == "C_ID"
    assert len(rubis.relationships) == 6


def test_multiplicity_direction(rubis):
    r = rubis.rel("U_IDandB_ID")  # "U_ID": {"B_ID": "1~15"}
    assert r.count_of("B_ID") == 15  # bids per user
    assert r.count_of("U_ID") == 1  # users per bid
    # the Java prototype looked up by alphabetical order and got these backwards
    assert r.count_of("B_ID", legacy=True) == 1
    assert r.count_of("U_ID", legacy=True) == 15


def test_workload(rubis_wl):
    assert len(rubis_wl) == 12
    assert rubis_wl[0].atoms[0] == "U_ID"
    assert abs(sum(q.frequency for q in rubis_wl) - 1) < 1e-6


def test_bad_inputs(rubis):
    with pytest.raises(ValueError, match="exactly one"):
        er_from_dict({"atoms": [{"X": {"A": 1}}], "relationships": []})
    with pytest.raises(ValueError, match="unknown entity"):
        er_from_dict(
            {
                "atoms": [{"X": {"*A": {"count": 1, "size": 1}}}],
                "relationships": [{"A": {"B": "1~2"}}],
            }
        )
    with pytest.raises(ValueError, match="unknown atoms"):
        workload_from_dict({"queries": [{"frequency": 1, "selectName": "NOPE"}]}, rubis)
