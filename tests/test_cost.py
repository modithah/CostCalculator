import pytest

from docdesign.cost.objectives import (
    Settings,
    average_depth,
    bounds,
    evaluate,
    weighted_heterogeneity,
)
from docdesign.cost.size import collection_stats
from docdesign.model.design import collection, design, entity_struct, validate

MB = 1_000_000
RAW = 1_297_000_056  # sum over entities of (id + attributes) * count


def test_raw_size(rubis):
    assert rubis.raw_size() == RAW


def test_table7_storage_breakdown(rubis, fixture_design):
    d = fixture_design("table7")
    validate(rubis, d)
    e = evaluate(rubis, (), d)
    # raw - region collection + embedded region (14B) + "REGION" key (6B) per user
    # + U_ID refs in products/bids/comments + "BIDS"/"COMMENTS" list keys per product
    expected = RAW - 56 + 14 * 500_000 + 6 * 500_000 + 4 * (2.5 + 7.5 + 5) * MB + (4 + 8) * 2.5 * MB
    assert e.storage == pytest.approx(expected)


def test_listing1_storage(rubis, fixture_design):
    e = evaluate(rubis, (), fixture_design("listing1"))
    refs = 2 * MB + (20 + 30 + 10) * MB + (20 + 20) * MB + 30 * MB
    assert e.storage == pytest.approx(RAW + refs)


def test_multipliers_follow_relationship_paths(rubis, fixture_design):
    d = fixture_design("table7")
    product = next(c for c in d if any(s.root == "P_ID" for s in c.structs))
    st = collection_stats(rubis, product)
    assert st.doc_count == 2_500_000
    assert st.multipliers["B_ID"] == 7_500_000
    assert st.multipliers["C_ID"] == 5_000_000
    assert st.multipliers["U_ID"] == 2_500_000 + 7_500_000 + 5_000_000


def test_query_cost_tradeoff(rubis, rubis_wl, fixture_design):
    t7 = evaluate(rubis, rubis_wl, fixture_design("table7"))
    l1 = evaluate(rubis, rubis_wl, fixture_design("listing1"))
    assert t7.out_of_scope is None and l1.out_of_scope is None
    assert t7.query_cost < l1.query_cost  # embedding helps queries...
    assert t7.storage < l1.storage or t7.depth > l1.depth  # ...at a price elsewhere
    assert len(t7.per_query) == len(rubis_wl)


def test_oversized_documents_get_worst_case(rubis, rubis_wl, fixture_design):
    e = evaluate(rubis, rubis_wl, fixture_design("embedded"))
    assert e.out_of_scope is not None
    assert e.query_cost == bounds(rubis, rubis_wl).query[1]


def test_depth_and_heterogeneity(rubis, fixture_design):
    t7 = fixture_design("table7")
    assert average_depth(t7) == 2.0
    assert weighted_heterogeneity(t7) == 0.0
    mixed = design(collection(entity_struct(rubis, "R_ID"), entity_struct(rubis, "B_ID")))
    assert weighted_heterogeneity(mixed) == 2.0  # 2 types at level 0 -> 2 ** 1
    legacy = evaluate(rubis, (), t7, Settings(legacy=True))
    assert legacy.depth == 2.0 and legacy.heterogeneity == 1.0


def test_collection_names(rubis, fixture_design):
    from docdesign.model.design import Lst, Struct
    from docdesign.model.design_io import collection_names, render

    assert set(render(rubis, fixture_design("table7"))) == {"USER-REGION", "PRODUCT-BID-COMMENT"}
    assert set(render(rubis, fixture_design("listing1"))) == {
        "REGION",
        "USER",
        "PRODUCT",
        "COMMENT",
        "BID",
    }
    d = fixture_design("listing1")
    link = Struct("U_ID", frozenset({"U_ID", "R_ID"}), frozenset({"R_IDandU_ID"}))
    names = collection_names(rubis, type(d)(d.collections | {Lst(frozenset({link}))}))
    assert "USER_REFS_REGION" in names and len(set(names)) == len(names)
