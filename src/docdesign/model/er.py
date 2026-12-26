"""The immutable input graph: entities (class atoms), attributes and relationships.

Input format (unchanged from the Java prototype)::

    {"atoms": [{"USER": {"*U_ID": {"count": 500000, "size": 4}, "U_F_NAME": 20}}],
     "relationships": [{"R_ID": {"U_ID": "1~125000"}}]}

The key prefixed with ``*`` is the class atom (entity identifier); the other keys are attribute
atoms with their byte size. A relationship ``{"A": {"B": "x~y"}}`` means: each ``B`` relates to
``x`` instances of ``A`` and each ``A`` relates to ``y`` instances of ``B``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path


@dataclass(frozen=True)
class Entity:
    id: str  # class atom name, e.g. "U_ID"
    label: str  # entity name, e.g. "USER"
    count: int
    size: int  # size of the identifier in bytes
    attributes: tuple[tuple[str, int], ...]  # (attribute name, size)

    @property
    def attribute_names(self) -> frozenset[str]:
        return frozenset(a for a, _ in self.attributes)


@dataclass(frozen=True)
class Relationship:
    a: str
    b: str
    a_per_b: float  # how many `a` instances relate to one `b`
    b_per_a: float  # how many `b` instances relate to one `a`

    @property
    def name(self) -> str:
        return f"{self.a}and{self.b}"

    def other(self, atom: str) -> str:
        if atom == self.a:
            return self.b
        if atom == self.b:
            return self.a
        raise KeyError(f"{atom} is not an end of {self.name}")

    def touches(self, atom: str) -> bool:
        return atom in (self.a, self.b)

    def count_of(self, target: str, legacy: bool = False) -> float:
        """Number of ``target`` instances reached from one instance of the other end.

        ``legacy=True`` reproduces the Java prototype, which looked multiplicities up by the
        alphabetical order of the two atom names instead of the declared direction.
        """
        if legacy:
            order = sorted((self.a, self.b))
            return (self.a_per_b, self.b_per_a)[order.index(target)]
        if target == self.b:
            return self.b_per_a
        if target == self.a:
            return self.a_per_b
        raise KeyError(f"{target} is not an end of {self.name}")


@dataclass(frozen=True)
class ERGraph:
    entities: tuple[Entity, ...]
    relationships: tuple[Relationship, ...]
    _by_id: dict[str, Entity] = field(init=False, repr=False, compare=False, hash=False)
    _memo: dict = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_id", {e.id: e for e in self.entities})
        object.__setattr__(self, "_memo", {})
        seen: set[str] = set()
        for e in self.entities:
            for name in (e.id, *e.attribute_names):
                if name in seen:
                    raise ValueError(f"duplicate atom name {name!r}")
                seen.add(name)
        for r in self.relationships:
            for end in (r.a, r.b):
                if end not in self._by_id:
                    raise ValueError(f"relationship {r.name} refers to unknown entity id {end!r}")

    def memo(self, key, compute):
        """Per-graph memoisation of pure functions of (graph, key); bounded in size."""
        try:
            return self._memo[key]
        except KeyError:
            if len(self._memo) > 400_000:
                self._memo.clear()
            value = self._memo[key] = compute()
            return value

    # --- lookups -------------------------------------------------------------------------------
    def entity(self, entity_id: str) -> Entity:
        return self._by_id[entity_id]

    def is_class(self, atom: str) -> bool:
        return atom in self._by_id

    @cached_property
    def owner(self) -> dict[str, str]:
        """attribute name -> entity id that owns it (class atoms map to themselves)."""
        out: dict[str, str] = {}
        for e in self.entities:
            out[e.id] = e.id
            for a in e.attribute_names:
                out[a] = e.id
        return out

    @cached_property
    def atom_size(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self.entities:
            out[e.id] = e.size
            out.update(dict(e.attributes))
        return out

    @cached_property
    def rel_by_name(self) -> dict[str, Relationship]:
        return {r.name: r for r in self.relationships}

    def rel(self, name: str) -> Relationship:
        return self.rel_by_name[name]

    def rels_of(self, entity_id: str) -> list[Relationship]:
        return [r for r in self.relationships if r.touches(entity_id)]

    @property
    def all_atoms(self) -> frozenset[str]:
        return frozenset(self.owner)

    @property
    def entity_ids(self) -> tuple[str, ...]:
        return tuple(e.id for e in self.entities)

    def attributes_of(self, entity_id: str) -> frozenset[str]:
        return self.entity(entity_id).attribute_names

    def label(self, entity_id: str) -> str:
        return self.entity(entity_id).label

    def raw_size(self) -> float:
        """Size of a fully normalised design without any key/name overhead."""
        return float(
            sum((e.size + sum(s for _, s in e.attributes)) * e.count for e in self.entities)
        )

    def iter_atoms(self) -> Iterator[str]:
        for e in self.entities:
            yield e.id
            yield from (a for a, _ in e.attributes)


# --- loading ---------------------------------------------------------------------------------
def _parse_mult(text: str) -> tuple[float, float]:
    parts = [float(p) for p in str(text).split("~")]
    if len(parts) == 1:
        parts = [1.0, parts[0]]
    if len(parts) != 2:
        raise ValueError(f"bad multiplicity {text!r}, expected 'x~y'")
    return parts[0], parts[1]


def er_from_dict(doc: dict) -> ERGraph:
    entities: list[Entity] = []
    for block in doc["atoms"]:
        for label, members in block.items():
            ident = [k for k in members if k.startswith("*")]
            if len(ident) != 1:
                raise ValueError(f"entity {label!r} must have exactly one '*' identifier")
            key = ident[0]
            info = members[key]
            attrs = tuple((k, int(v)) for k, v in members.items() if k != key)
            entities.append(
                Entity(
                    id=key[1:],
                    label=label,
                    count=int(info["count"]),
                    size=int(info["size"]),
                    attributes=attrs,
                )
            )
    rels: list[Relationship] = []
    for block in doc.get("relationships", []):
        for a, targets in block.items():
            for b, mult in targets.items():
                x, y = _parse_mult(mult)
                rels.append(Relationship(a=a, b=b, a_per_b=x, b_per_a=y))
    return ERGraph(entities=tuple(entities), relationships=tuple(rels))


def load_er(path: str | Path) -> ERGraph:
    return er_from_dict(json.loads(Path(path).read_text()))


def check_atoms(er: ERGraph, atoms: Iterable[str]) -> None:
    unknown = sorted(set(atoms) - er.all_atoms)
    if unknown:
        raise ValueError(f"unknown atoms: {unknown}")
