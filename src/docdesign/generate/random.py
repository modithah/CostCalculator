"""Random valid initial designs (paper Sect. 5.1, Algorithms 2-4).

Relationships between entities are picked one at a time (preferring ones connected to the last
picked entity). Each one is stored on the left, right or both entities, as a reference or as a
nested list, extending an existing connected component when possible. With probability
``p_skip`` an intermediate entity of a chain is skipped (only the relationship is stored, so e.g.
a region can list its bids without the users in between). Entities that end up without a
document of their own get their own collection, so no information is lost.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum

from docdesign.model.design import Design, InvalidDesign, Lst, Struct, validate
from docdesign.model.er import ERGraph


class Kind(Enum):
    ROOT = "root"
    NEST = "nest"
    REF = "ref"
    SKIP = "skip"


@dataclass(eq=False)
class CNode:
    frm: str | None
    to: str
    rel: str | None
    kind: Kind
    children: list[CNode] = field(default_factory=list)

    def postorder(self) -> list[CNode]:
        out: list[CNode] = []
        for c in self.children:
            out.extend(c.postorder())
        out.append(self)
        return out


@dataclass
class _Elements:
    atoms: set[str] = field(default_factory=set)
    rels: set[str] = field(default_factory=set)
    children: set[Struct | Lst] = field(default_factory=set)

    def merge(self, other: _Elements) -> None:
        self.atoms |= other.atoms
        self.rels |= other.rels
        self.children |= other.children


class _Generator:
    def __init__(self, er: ERGraph, rng: random.Random, p_skip: float) -> None:
        self.er = er
        self.rng = rng
        self.p_skip = p_skip
        self.comps: list[CNode] = []
        self.pool: list[str] = [r.name for r in er.relationships]
        self.skipped: set[str] = set()

    def _attach(self, parent: str, child: str, rel: str) -> None:
        """Algorithm 3 for one direction: extend a component or start a new one."""
        kind = self.rng.choice((Kind.REF, Kind.NEST))
        for comp in self.comps:
            for node in comp.postorder():
                if (
                    node.to == parent
                    and node.frm != child
                    and all(c.rel != rel for c in node.children)
                ):
                    had_children = bool(node.children)
                    node.children.append(CNode(parent, child, rel, kind))
                    if (
                        node.kind in (Kind.REF, Kind.NEST)
                        and not had_children
                        and node.rel is not None
                        and node.rel not in self.skipped
                        and self.rng.random() < self.p_skip
                    ):
                        node.kind = Kind.SKIP
                        self.skipped.add(node.rel)
                        self.pool.append(node.rel)  # must still be stored somewhere else
                    return
        root = CNode(None, parent, None, Kind.ROOT, [CNode(parent, child, rel, kind)])
        self.comps.append(root)

    def _choose(self, rel_name: str) -> str:
        r = self.er.rel(rel_name)
        side = self.rng.choice(("left", "right", "both"))
        if side in ("left", "both"):
            self._attach(r.a, r.b, rel_name)
        if side in ("right", "both"):
            self._attach(r.b, r.a, rel_name)
        if side == "both":
            side = self.rng.choice(("left", "right"))
        return r.a if side == "left" else r.b

    def run(self) -> list[CNode]:
        """Algorithm 2."""
        explore: list[str] = []
        while self.pool or explore:
            if explore:
                nxt = explore.pop(self.rng.randrange(len(explore)))
                if nxt in self.pool:
                    self.pool.remove(nxt)
            else:
                nxt = self.pool.pop(self.rng.randrange(len(self.pool)))
            root = self._choose(nxt)
            for r in self.er.rels_of(root):
                if r.name in self.pool and r.name not in explore:
                    explore.append(r.name)
        return self.comps

    # --- Algorithm 4 ---------------------------------------------------------------------------
    def build(self, node: CNode) -> _Elements:
        el = _Elements()
        for child in node.children:
            el.merge(self.build(child))
        if node.kind is Kind.SKIP:
            assert node.rel is not None
            el.rels.add(node.rel)
            return el
        if node.kind is Kind.REF:
            assert node.rel is not None
            el.atoms.add(node.to)
            el.rels.add(node.rel)
            return el
        doc = Struct(
            node.to,
            frozenset({node.to, *self.er.attributes_of(node.to), *el.atoms}),
            frozenset(el.rels),
            frozenset(el.children),
        )
        if node.kind is Kind.NEST:
            assert node.rel is not None
            return _Elements(children={Lst(frozenset({doc}), frozenset({node.rel}))})
        return _Elements(children={Lst(frozenset({doc}))})  # ROOT -> a collection


def random_design(
    er: ERGraph, rng: random.Random | None = None, p_skip: float = 0.25, max_tries: int = 1000
) -> Design:
    """A random valid design. Retries in the rare case a cyclic ER yields an invalid one."""
    rng = rng or random.Random()
    for _ in range(max_tries):
        gen = _Generator(er, rng, p_skip)
        colls: set[Lst] = set()
        for comp in gen.run():
            colls |= {c for c in gen.build(comp).children if isinstance(c, Lst)}
        stored = set()
        for c in colls:
            _collect_roots(c, stored)
        for e in er.entity_ids:
            if e not in stored:
                colls.add(Lst(frozenset({Struct(e, frozenset({e, *er.attributes_of(e)}))})))
        d = Design(frozenset(colls))
        try:
            validate(er, d)
        except InvalidDesign:
            continue
        return d
    raise RuntimeError("could not generate a valid random design")


def _collect_roots(node: Struct | Lst, out: set[str]) -> None:
    if isinstance(node, Struct):
        out.add(node.root)
        for c in node.children:
            _collect_roots(c, out)
    else:
        for s in node.structs:
            _collect_roots(s, out)
