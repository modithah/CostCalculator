"""Collection sizes and atom multipliers (port of ``CostOperations.CalculateSize``).

For every collection we compute:

* ``size``: total bytes (atom values plus the key-name overhead of embedded documents/lists),
* ``multipliers``: atom -> number of stored instances of that atom in the collection,
* ``doc_count``: number of top-level documents.

Differences from the Java prototype (all deliberate fixes):

* multiplicities follow the declared relationship direction (``legacy=True`` restores the
  alphabetical-order lookup the Java code used),
* atoms inside nested documents are multiplied along their relationship path (the Java code used
  1, under-counting references stored in nested documents),
* atoms stored more than once in a collection are summed instead of "last one wins",
* key names are the entity labels (``REGION``, ``BIDS``) instead of random UUID-based names,
  and an embedded document's key is counted once per instance (the Java code multiplied it by
  the parent's document count twice).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from docdesign.model.design import Lst, Struct, bfs_parents, rel_path, sorted_nodes
from docdesign.model.er import ERGraph


@dataclass
class CollectionStats:
    size: float = 0.0
    doc_count: float = 0.0
    multipliers: dict[str, float] = field(default_factory=dict)
    roots: tuple[str, ...] = ()
    units: list[CollectionStats] = field(default_factory=list)  # one per top-level doc type

    @property
    def avg_doc_size(self) -> float:
        return self.size / self.doc_count if self.doc_count else 0.0


def struct_name(er: ERGraph, s: Struct) -> str:
    return er.label(s.root)


def list_name(er: ERGraph, lst: Lst) -> str:
    return "_".join(sorted({er.label(s.root) for s in lst.structs})) + "S"


def path_multiplier(
    er: ERGraph, root: str, rels: frozenset[str], target: str, legacy: bool
) -> float:
    if target == root:
        return 1.0
    path = rel_path(bfs_parents(er, root, rels), target)
    if not path:
        return 1.0
    m = 1.0
    for rel, _src, dst in path:
        m *= er.rel(rel).count_of(dst, legacy=legacy)
    return m


class _Acc:
    def __init__(self) -> None:
        self.size = 0.0
        self.mult: dict[str, float] = defaultdict(float)

    def add(self, size: float, mult: dict[str, float], factor: float) -> None:
        self.size += size * factor
        for k, v in mult.items():
            self.mult[k] += v * factor


def _struct(
    er: ERGraph, s: Struct, top: bool, overhead: float, legacy: bool
) -> tuple[float, dict[str, float]]:
    acc = _Acc()
    acc.size += overhead
    base = float(er.entity(s.root).count) if top else 1.0
    for atom in sorted(s.atoms):
        m = base * path_multiplier(er, s.root, s.rels, er.owner[atom], legacy)
        acc.add(er.atom_size[atom], {atom: 1.0}, m)
    for child in sorted_nodes(s.children):
        if isinstance(child, Struct):
            m = base * path_multiplier(er, s.root, s.rels, child.root, legacy)
            # an embedded (non-list) document repeats its key name for every instance
            # (``COMMENT_1``, ``COMMENT_2``, ... in the flattened representation)
            size, mult = _struct(er, child, False, float(len(struct_name(er, child))), legacy)
            acc.add(size, mult, m)
        else:
            size, mult = _list(er, child, s, top, legacy)
            acc.add(size, mult, 1.0)
    return acc.size, dict(acc.mult)


def _list(
    er: ERGraph, lst: Lst, parent: Struct, parent_top: bool, legacy: bool
) -> tuple[float, dict[str, float]]:
    acc = _Acc()
    base = float(er.entity(parent.root).count) if parent_top else 1.0
    acc.size += len(list_name(er, lst)) * base
    rels = parent.rels | lst.rels
    for child in sorted_nodes(lst.structs):
        m = base * path_multiplier(er, parent.root, rels, child.root, legacy)
        size, mult = _struct(er, child, False, 0.0, legacy)
        acc.add(size, mult, m)
    return acc.size, dict(acc.mult)


def collection_stats(er: ERGraph, coll: Lst, legacy: bool = False) -> CollectionStats:
    """Memoised per graph (collections are immutable); do not mutate the result."""
    return er.memo(("stats", coll, legacy), lambda: _collection_stats(er, coll, legacy))


def _collection_stats(er: ERGraph, coll: Lst, legacy: bool) -> CollectionStats:
    acc = _Acc()
    roots = []
    docs = 0.0
    units = []
    for top in sorted_nodes(coll.structs):
        size, mult = _struct(er, top, True, 0.0, legacy)
        acc.add(size, mult, 1.0)
        roots.append(top.root)
        count = float(er.entity(top.root).count)
        docs += count
        units.append(
            CollectionStats(size=size, doc_count=count, multipliers=mult, roots=(top.root,))
        )
    return CollectionStats(
        size=acc.size,
        doc_count=docs,
        multipliers=dict(acc.mult),
        roots=tuple(roots),
        units=units,
    )
