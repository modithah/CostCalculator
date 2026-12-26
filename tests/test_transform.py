import random

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from docdesign.generate.random import random_design
from docdesign.model.design import Lst, Struct, design, entity_struct, is_valid, validate
from docdesign.model.er import er_from_dict
from docdesign.transform.ops import DEFAULT_OPS, PAPER_OPS, neighbours

# Products and comments, the paper's Fig. 5 example.
PC = er_from_dict(
    {
        "atoms": [
            {"PRODUCT": {"*P_ID": {"count": 1000, "size": 4}, "P_NAME": 20}},
            {"COMMENT": {"*C_ID": {"count": 2000, "size": 4}, "C_TEXT": 50}},
        ],
        "relationships": [{"P_ID": {"C_ID": "1~2"}}],
    }
)
REL = "P_IDandC_ID"


def _step(d, op, detail_part=""):
    found = [m for m in neighbours(PC, d, DEFAULT_OPS) if m.op == op and detail_part in m.detail]
    assert len(found) == 1, (op, detail_part, [str(m) for m in neighbours(PC, d)])
    return found[0].design


def test_fig5_chain():
    comment = entity_struct(PC, "C_ID")
    # Design 1: products reference comments, comments in their own collection
    d1 = design(
        Lst(frozenset({entity_struct(PC, "P_ID", ["C_ID"], [REL])})), Lst(frozenset({comment}))
    )
    validate(PC, d1)
    d2 = _step(d1, "union")  # same (heterogeneous) collection
    assert len(d2.collections) == 1 and len(next(iter(d2)).structs) == 2
    assert _step(d2, "segregate", "COMMENT") == d1
    d3 = _step(d2, "embed")  # comments embedded as flattened documents
    (top,) = next(iter(d3)).structs
    assert top.root == "P_ID" and top.structs == {comment} and "C_ID" not in top.atoms
    d4 = _step(d3, "flatten", "doc COMMENT")  # comment fields directly inside the product
    (top4,) = next(iter(d4)).structs
    assert {"C_ID", "C_TEXT"} <= top4.atoms and not top4.children
    assert _step(d4, "nest", "COMMENT") == d3
    d5 = _step(d3, "group")  # list of comments
    (top5,) = next(iter(d5)).structs
    (lst,) = top5.lists
    assert lst.structs == {comment} and lst.rels == {REL}
    assert _step(d5, "flatten", "list") == d3
    # split the comment out of the product again: back to design 2 / design 1
    assert _step(d4, "split", "move COMMENT") == d2
    assert _step(d4, "split_out", "move COMMENT") == d1


def test_invalid_designs_are_rejected():
    # comment attributes but no comment id / relationship anywhere -> information lost
    d = design(Lst(frozenset({entity_struct(PC, "P_ID")})))
    assert not is_valid(PC, d)
    # a reference without the relationship that connects it
    d = design(
        Lst(frozenset({entity_struct(PC, "P_ID", ["C_ID"])})),
        Lst(frozenset({entity_struct(PC, "C_ID")})),
    )
    assert not is_valid(PC, d)
    # dangling relationship in a struct
    d = design(
        Lst(frozenset({entity_struct(PC, "P_ID", [], [REL])})),
        Lst(frozenset({entity_struct(PC, "C_ID")})),
    )
    assert not is_valid(PC, d)


def test_paper_ops_only():
    d = random_design(PC, random.Random(0))
    ops = {m.op for m in neighbours(PC, d, PAPER_OPS)}
    assert ops <= set(PAPER_OPS)


seeds = st.integers(min_value=0, max_value=10_000)


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(seed=seeds)
def test_random_designs_are_valid_and_deterministic(rubis, seed):
    d = random_design(rubis, random.Random(seed))
    validate(rubis, d)
    assert d == random_design(rubis, random.Random(seed))


@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(seed=seeds)
def test_moves_keep_designs_valid_and_are_reversible(rubis, seed):
    rng = random.Random(seed)
    d = random_design(rubis, rng)
    # walk a few random steps so that lists, embedded docs and mixed collections appear
    for _ in range(4):
        moves = list(neighbours(rubis, d))
        if not moves:
            break
        d = rng.choice(moves).design
    for m in neighbours(rubis, d):
        validate(rubis, m.design)
        back = {n.design for n in neighbours(rubis, m.design)}
        if m.op == "group":
            assert d in back, f"flatten does not undo {m}"
        if m.op == "union" and "," not in m.detail and " in " not in m.detail:
            assert d in back, f"segregate does not undo {m}"
        if m.op == "nest":
            assert d in back, f"flatten does not undo {m}"


def test_neighbours_are_deterministic(rubis):
    d = random_design(rubis, random.Random(3))
    a = [(m.op, m.detail) for m in neighbours(rubis, d)]
    b = [(m.op, m.detail) for m in neighbours(rubis, d)]
    assert a == b and a


def test_struct_nodes_are_hashable_values():
    s1 = Struct("P_ID", frozenset({"P_ID"}))
    s2 = Struct("P_ID", frozenset({"P_ID"}))
    assert s1 == s2 and hash(s1) == hash(s2)
