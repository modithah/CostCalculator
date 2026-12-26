"""Access frequencies of collections and indexes (port of ``QueryCalculator.CalculateFrequency``).

For each query the smallest collection storing the selection atom answers it: its index on the
selection atom is hit ``frequency`` times and ``frequency * docs_per_value`` documents are read,
where ``docs_per_value = instances of the atom in the collection / distinct values of the atom``.
(The Java prototype divided by the collection's document count instead, which counts every
reference inside a document as a separate document read; ``distinct=None`` restores that.)

Projections that collection does not store are fetched by joining, breadth first, to the
smallest collection that stores both an already covered atom and a missing one; the join key's
index there is hit once per document read upstream.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from docdesign.cost.size import CollectionStats
from docdesign.model.workload import Workload

DOC = "~doc"  # pseudo-atom: reads of the collection's documents (``~dummy`` in Java)

Freqs = list[dict[str, float]]  # per collection: atom (or DOC) -> access frequency


@dataclass
class AccessFrequencies:
    per_query: list[Freqs]
    global_: Freqs  # normalised so that all entries sum to 1
    unanswerable: list[int]  # indices of queries whose projections cannot all be reached


def _empty(stats: list[CollectionStats]) -> Freqs:
    return [{DOC: 0.0, **dict.fromkeys(s.multipliers, 0.0)} for s in stats]


def _smallest(stats: list[CollectionStats], idxs: list[int]) -> int:
    return min(idxs, key=lambda i: (stats[i].size, i))


def access_frequencies(
    stats: list[CollectionStats], workload: Workload, distinct: dict[str, float] | None = None
) -> AccessFrequencies:
    """``distinct``: atom -> number of distinct values (``None`` = Java behaviour)."""

    def docs_per_value(ci: int, atom: str) -> float:
        st = stats[ci]
        if distinct is None:
            return st.multipliers[atom] / st.doc_count
        return st.multipliers[atom] / distinct[atom]

    glob = _empty(stats)
    per_query: list[Freqs] = []
    unanswerable: list[int] = []
    for qi, q in enumerate(workload):
        freqs = _empty(stats)
        remaining = list(q.atoms)
        select = remaining[0]
        with_select = [i for i, s in enumerate(stats) if select in s.multipliers]
        if not with_select:
            unanswerable.append(qi)
            per_query.append(freqs)
            continue
        first = _smallest(stats, with_select)
        freqs[first][select] += q.frequency
        freqs[first][DOC] += q.frequency * docs_per_value(first, select)
        winners = deque([first])
        while winners and remaining:
            main = winners.popleft()
            covered = [a for a in remaining if a in stats[main].multipliers]
            remaining = [a for a in remaining if a not in stats[main].multipliers]
            done: set[str] = set()
            for atm in covered:
                for rem in remaining:
                    if rem in done:
                        continue
                    cands = [
                        i
                        for i, s in enumerate(stats)
                        if rem in s.multipliers and atm in s.multipliers
                    ]
                    if not cands:
                        continue
                    nxt = _smallest(stats, cands)
                    reads = freqs[main][DOC]
                    freqs[nxt][atm] += reads
                    freqs[nxt][DOC] += reads * docs_per_value(nxt, atm)
                    winners.append(nxt)
                    done.update(stats[nxt].multipliers)
        if remaining:
            unanswerable.append(qi)
        per_query.append(freqs)
        for g, local in zip(glob, freqs, strict=True):
            for k, v in local.items():
                g[k] += v
    total = sum(v for g in glob for v in g.values())
    if total > 0:
        glob = [{k: v / total for k, v in g.items()} for g in glob]
    return AccessFrequencies(per_query=per_query, global_=glob, unanswerable=unanswerable)
