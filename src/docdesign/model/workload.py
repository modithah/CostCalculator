"""Design-independent query workload.

Input format (unchanged from the Java prototype)::

    {"queries": [{"name": "...", "frequency": 0.2, "selectName": "U_ID",
                  "projections": ["B_ID", "B_PRICE"]}]}
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from docdesign.model.er import ERGraph, check_atoms


@dataclass(frozen=True)
class Query:
    name: str
    frequency: float
    select: str
    projections: tuple[str, ...]

    @property
    def atoms(self) -> tuple[str, ...]:
        """Selection atom first, then the projections (without repeating the selection)."""
        return (self.select, *(p for p in self.projections if p != self.select))


Workload = tuple[Query, ...]


def workload_from_dict(doc: dict, er: ERGraph | None = None) -> Workload:
    queries = tuple(
        Query(
            name=str(q.get("name", f"q{i}")),
            frequency=float(q["frequency"]),
            select=str(q["selectName"]),
            projections=tuple(str(p) for p in q.get("projections", [])),
        )
        for i, q in enumerate(doc["queries"])
    )
    if er is not None:
        for q in queries:
            check_atoms(er, q.atoms)
    return queries


def load_workload(path: str | Path, er: ERGraph | None = None) -> Workload:
    return workload_from_dict(json.loads(Path(path).read_text()), er)
