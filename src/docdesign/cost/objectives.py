"""The four objectives and the normalised weighted loss (paper Sect. 3.3).

* query cost ``CF_Q``: per query, sum over collections and indexes of access frequency x miss
  rate (port of ``CostCalculator.calculateCost``),
* storage ``CF_S``: total bytes of the collections,
* depth ``CF_D``: average root-to-leaf document depth (paper) or the maximum depth (legacy),
* heterogeneity ``CF_H``: level-weighted average number of document types per collection/list
  (paper) or the maximum number of embedded documents in any hyperedge (legacy).

loss = sum_k w_k * (CF_k - min_k) / (max_k - min_k)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from docdesign.cost.access import DOC, AccessFrequencies, Freqs, access_frequencies
from docdesign.cost.cache import (
    DEFAULT_MEMORY,
    MAX_DOC_SIZE,
    CollectionSpec,
    IndexSpec,
    OutOfScope,
    miss_rates,
)
from docdesign.cost.size import CollectionStats, collection_stats
from docdesign.model.design import Design, Lst, Struct, members
from docdesign.model.er import ERGraph
from docdesign.model.workload import Workload


@dataclass(frozen=True)
class Weights:
    query: float = 0.7
    storage: float = 0.2
    depth: float = 0.05
    heterogeneity: float = 0.05

    @classmethod
    def parse(cls, text: str) -> Weights:
        parts = [float(x) for x in text.split(",")]
        if len(parts) != 4:
            raise ValueError("weights are 'query,storage,depth,heterogeneity'")
        return cls(*parts)


@dataclass(frozen=True)
class Settings:
    weights: Weights = Weights()
    memory: float = DEFAULT_MEMORY
    legacy: bool = False  # Java-compatible multiplicities and max-based depth/heterogeneity


@dataclass
class Evaluation:
    query_cost: float
    storage: float
    depth: float
    heterogeneity: float
    loss: float
    per_query: list[float] = field(default_factory=list)
    stats: list[CollectionStats] = field(default_factory=list)
    miss: dict[str, float] = field(default_factory=dict)
    out_of_scope: str | None = None
    unanswerable: list[str] = field(default_factory=list)

    def objectives(self) -> dict[str, float]:
        return {
            "query_cost": self.query_cost,
            "storage": self.storage,
            "depth": self.depth,
            "heterogeneity": self.heterogeneity,
        }


# --- bounds -----------------------------------------------------------------------------------
@dataclass(frozen=True)
class Bounds:
    query: tuple[float, float]
    storage: tuple[float, float]
    depth: tuple[float, float]
    heterogeneity: tuple[float, float]
    per_query_worst: tuple[float, ...] = ()  # cost charged to a query a design cannot answer


def worst_query_cost(er: ERGraph, workload: Workload, legacy: bool = False) -> float:
    """Upper bound of ``CF_Q``: every document reached by traversing the ER graph is a miss.

    Port of ``Transformations.getCostMinMax`` (without mutating the workload), using a
    deterministic depth-first traversal.
    """
    total = 0.0
    for q in workload:
        wanted = set(q.atoms)
        start = er.owner[q.select]
        reach = {start: 1.0}
        stack = [start]
        wanted.discard(q.select)
        wanted -= er.attributes_of(start)
        while stack and wanted:
            cur = stack.pop()
            for r in sorted(er.rels_of(cur), key=lambda r: r.name, reverse=True):
                nxt = r.other(cur)
                if nxt in reach:
                    continue
                val = r.count_of(nxt, legacy=legacy) * reach[cur]
                reach[nxt] = val
                total += val
                wanted.discard(nxt)
                wanted -= er.attributes_of(nxt)
                stack.append(nxt)
    return total


def distinct_values(er: ERGraph) -> dict[str, float]:
    """Distinct values per atom: the owning entity's instance count."""
    return {a: float(er.entity(owner).count) for a, owner in er.owner.items()}


def normalised_design(er: ERGraph) -> Design:
    """One collection per entity; every relationship stored as references on both sides."""
    colls = []
    for e in er.entity_ids:
        rels = er.rels_of(e)
        atoms = {e, *er.attributes_of(e), *(r.other(e) for r in rels)}
        colls.append(Lst(frozenset({Struct(e, frozenset(atoms), frozenset(r.name for r in rels))})))
    return Design(frozenset(colls))


def normalised_access_costs(er: ERGraph, workload: Workload) -> list[float]:
    """Per-query cost of :func:`normalised_design` if every document and index access missed."""
    d = normalised_design(er)
    stats = [collection_stats(er, c) for c in d]
    acc = access_frequencies(stats, workload, distinct_values(er))
    costs = [sum(v for f in q for v in f.values()) for q in acc.per_query]
    answered = [c for i, c in enumerate(costs) if i not in acc.unanswerable]
    fallback = max(answered, default=1.0)
    return [fallback if i in acc.unanswerable else c for i, c in enumerate(costs)]


def bounds(er: ERGraph, workload: Workload, legacy: bool = False) -> Bounds:
    """Utopia/maximum points used to normalise the objectives.

    The query maximum is the all-miss cost of the normalised design. (The Java prototype summed
    every instance reachable in the ER graph, which for RUBiS is ~10^5 times larger than any
    real design's cost and made the query weight irrelevant; ``legacy=True`` restores it.)
    """
    n = float(len(er.entities))
    raw = er.raw_size()
    per_query = normalised_access_costs(er, workload)
    qmax = worst_query_cost(er, workload, legacy) if legacy else sum(per_query)
    return Bounds(
        per_query_worst=tuple(per_query),
        query=(0.0, max(qmax, 1e-12)),
        storage=(raw, 10.0 * raw),
        depth=(1.0, max(n, 2.0)),
        heterogeneity=(1.0, max(n, 2.0)) if legacy else (0.0, max(n, 1.0)),
    )


# --- depth and heterogeneity --------------------------------------------------------------------
def _legacy_depth(design: Design) -> float:
    """Java ``CalculateDepth``: collections and top docs are level 1, each nested doc adds 1."""
    best = 0.0
    stack: list[tuple[Struct | Lst, float, bool]] = [(c, 1.0, True) for c in design]
    while stack:
        node, d, is_collection = stack.pop()
        best = max(best, d)
        for child in members(node):
            nested = isinstance(child, Struct) and not is_collection
            stack.append((child, d + 1.0 if nested else d, False))
    return best


def _legacy_heterogeneity(design: Design) -> float:
    best = 0.0
    stack: list[Struct | Lst] = list(design)
    while stack:
        node = stack.pop()
        if isinstance(node, Struct):
            best = max(best, float(len(node.structs)))
        stack.extend(members(node))
    return best


def average_depth(design: Design) -> float:
    """Mean length of the root-to-leaf branches of all top-level documents (paper ``CF_D``)."""
    lengths: list[int] = []

    def rec(s: Struct, depth: int) -> None:
        nested = [c for c in s.structs] + [t for lst in s.lists for t in lst.structs]
        if not nested:
            lengths.append(depth)
        for child in nested:
            rec(child, depth + 1)

    for coll in design:
        for top in coll.structs:
            rec(top, 1)
    return sum(lengths) / len(lengths) if lengths else 0.0


def weighted_heterogeneity(design: Design) -> float:
    """Paper ``CF_H``: average over collections/lists of ``n ** (lv + 1)`` for heterogeneous ones.

    ``n`` is the number of distinct document types (roots) in the collection/list and ``lv`` its
    nesting level (collections are level 0). Homogeneous ones count as 0.
    """
    values: list[float] = []

    def visit_list(lst: Lst, level: int) -> None:
        n = len({s.root for s in lst.structs})
        values.append(float(n ** (level + 1)) if n > 1 else 0.0)
        for s in lst.structs:
            visit_struct(s, level)

    def visit_struct(s: Struct, level: int) -> None:
        for child in s.children:
            if isinstance(child, Lst):
                visit_list(child, level + 1)
            else:
                visit_struct(child, level)

    for coll in design:
        visit_list(coll, 0)
    return sum(values) / len(values) if values else 0.0


# --- query cost ---------------------------------------------------------------------------------
def solver_specs(
    er: ERGraph, stats: list[CollectionStats], acc: AccessFrequencies
) -> tuple[list[CollectionSpec], dict[tuple[int, str], str]]:
    """Port of ``CostCalculator.generateSolverData``: data + one index per accessed atom."""
    specs: list[CollectionSpec] = []
    names: dict[tuple[int, str], str] = {}
    for ci, (st, glob) in enumerate(zip(stats, acc.global_, strict=True)):
        if glob.get(DOC, 0.0) == 0.0:
            continue
        cname = f"collection_{len(specs) + 1}"
        names[(ci, DOC)] = cname
        docs = st.doc_count
        spec = CollectionSpec(cname, st.size / docs, docs, glob[DOC])
        k = 1
        for root in dict.fromkeys(st.roots):
            if glob.get(root, 0.0) != 0.0:
                iname = f"{cname}_index_{k}"
                spec.indexes.append(IndexSpec(iname, True, 1.0, docs, glob[root]))
                names[(ci, root)] = iname
                k += 1
        for atom in sorted(glob):
            if atom == DOC or atom in st.roots or glob[atom] == 0.0:
                continue
            iname = f"{cname}_index_{k}"
            mult = st.multipliers[atom]
            spec.indexes.append(IndexSpec(iname, False, mult / docs, mult, glob[atom]))
            names[(ci, atom)] = iname
            k += 1
        specs.append(spec)
    return specs, names


def collection_access(
    er: ERGraph, stats: list[CollectionStats], workload: Workload, legacy: bool
) -> AccessFrequencies:
    """Access frequencies per collection.

    Queries are routed per document type (each top-level struct of a collection is its own
    access unit, so a query cannot combine fields of two unrelated documents that merely share a
    collection) and the frequencies are then summed per collection, which is what shares the
    cache. ``legacy=True`` routes per collection like the Java prototype.
    """
    if legacy:
        return access_frequencies(stats, workload, None)
    units = [u for st in stats for u in st.units]
    owner = [ci for ci, st in enumerate(stats) for _ in st.units]
    acc = access_frequencies(units, workload, distinct_values(er))

    def fold(freqs: Freqs) -> Freqs:
        out: Freqs = [{} for _ in stats]
        for ui, f in enumerate(freqs):
            target = out[owner[ui]]
            for k, v in f.items():
                target[k] = target.get(k, 0.0) + v
        return out

    return AccessFrequencies(
        per_query=[fold(q) for q in acc.per_query],
        global_=fold(acc.global_),
        unanswerable=acc.unanswerable,
    )


def evaluate(
    er: ERGraph,
    workload: Workload,
    design: Design,
    settings: Settings = Settings(),
    bnds: Bounds | None = None,
) -> Evaluation:
    legacy = settings.legacy
    colls = list(design)
    stats = [collection_stats(er, c, legacy=legacy) for c in colls]
    storage = sum(s.size for s in stats)
    acc = collection_access(er, stats, workload, legacy)
    bnds = bnds or bounds(er, workload, legacy)
    per_query: list[float] = []
    miss: dict[str, float] = {}
    out_of_scope: str | None = None
    checked = stats if legacy else [u for st in stats for u in st.units]
    big = [s for s in checked if s.avg_doc_size > MAX_DOC_SIZE]
    if big:
        out_of_scope = f"average document of {big[0].avg_doc_size:.0f} bytes exceeds a block"
    else:
        specs, names = solver_specs(er, stats, acc)
        try:
            miss = miss_rates(specs, settings.memory)
        except OutOfScope as e:
            out_of_scope = str(e)
        else:
            for freqs in acc.per_query:
                cost = 0.0
                for ci, f in enumerate(freqs):
                    for atom, v in f.items():
                        name = names.get((ci, atom))
                        if name is not None and v:
                            cost += v * miss[name]
                per_query.append(cost)
    if out_of_scope is not None:
        query_cost = bnds.query[1]
    else:
        if not legacy:  # a query the design cannot answer costs its worst case
            for qi in acc.unanswerable:
                per_query[qi] = bnds.per_query_worst[qi]
        query_cost = sum(per_query)
    if legacy:
        depth, het = _legacy_depth(design), _legacy_heterogeneity(design)
    else:
        depth, het = average_depth(design), weighted_heterogeneity(design)
    w = settings.weights

    def norm(v: float, b: tuple[float, float]) -> float:
        return (v - b[0]) / (b[1] - b[0])

    loss = (
        w.query * norm(query_cost, bnds.query)
        + w.storage * norm(storage, bnds.storage)
        + w.depth * norm(depth, bnds.depth)
        + w.heterogeneity * norm(het, bnds.heterogeneity)
    )
    return Evaluation(
        query_cost=query_cost,
        storage=storage,
        depth=depth,
        heterogeneity=het,
        loss=loss,
        per_query=per_query,
        stats=stats,
        miss=miss,
        out_of_scope=out_of_scope,
        unanswerable=[workload[i].name for i in acc.unanswerable],
    )
