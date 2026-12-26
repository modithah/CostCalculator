"""Document-store design as an immutable hypergraph over the ER graph (paper Sect. 4).

A :class:`Design` is a set of collections. A collection is a top-level :class:`Lst` whose members
are top-level documents (:class:`Struct`). A struct has a root class atom, the atoms stored in it,
the relationships that connect those atoms to the root, and child structs (embedded documents)
or child lists (arrays of documents).

Mapping to the Java prototype's ``HyperedgeTypeEnum``:

=====================  ==================
here                   Java
=====================  ==================
collection (top Lst)   ``FirstLevel``
Struct in collection   ``SecondLevel``
Struct elsewhere       ``Struct``
Lst inside a Struct    ``Set``
=====================  ==================

All nodes are frozen and compared structurally, so two designs that store the same thing in the
same shape are equal and hash the same, which is what search memoisation needs.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Union

from docdesign.model.er import ERGraph


@dataclass(frozen=True)
class Struct:
    root: str
    atoms: frozenset[str]
    rels: frozenset[str] = frozenset()
    children: frozenset[Node] = frozenset()

    @property
    def structs(self) -> frozenset[Struct]:
        return frozenset(c for c in self.children if isinstance(c, Struct))

    @property
    def lists(self) -> frozenset[Lst]:
        return frozenset(c for c in self.children if isinstance(c, Lst))


@dataclass(frozen=True)
class Lst:
    structs: frozenset[Struct]
    rels: frozenset[str] = frozenset()


Node = Union[Struct, Lst]  # noqa: UP007 - needed at runtime for the forward reference


@dataclass(frozen=True)
class Design:
    collections: frozenset[Lst]

    def __iter__(self) -> Iterator[Lst]:
        return iter(sorted_nodes(self.collections))


Path = tuple[Node, ...]  # from a collection down to a node


# --- canonical ordering ------------------------------------------------------------------------
@lru_cache(maxsize=200_000)
def key(node: Node) -> tuple:
    """Deterministic, sortable structural key (independent of PYTHONHASHSEED)."""
    if isinstance(node, Struct):
        return (
            "S",
            node.root,
            tuple(sorted(node.atoms)),
            tuple(sorted(node.rels)),
            tuple(sorted(key(c) for c in node.children)),
        )
    return ("L", tuple(sorted(node.rels)), tuple(sorted(key(s) for s in node.structs)))


def design_key(design: Design) -> tuple:
    return tuple(sorted(key(c) for c in design.collections))


def sorted_nodes[T: (Struct, Lst, Node)](nodes: Iterable[T]) -> list[T]:
    return sorted(nodes, key=key)


def members(node: Node) -> list[Node]:
    """Child hyperedges in canonical order."""
    if isinstance(node, Struct):
        return sorted_nodes(node.children)
    return list(sorted_nodes(node.structs))


# --- traversal and rebuilding ------------------------------------------------------------------
def walk(design: Design) -> Iterator[Path]:
    """Yield the path to every node (collections first, depth first, canonical order)."""

    def rec(path: Path) -> Iterator[Path]:
        yield path
        for child in members(path[-1]):
            yield from rec((*path, child))

    for coll in design:
        yield from rec((coll,))


def with_members(node: Node, new_members: Iterable[Node]) -> Node:
    new = frozenset(new_members)
    if isinstance(node, Struct):
        return replace(node, children=new)
    if not all(isinstance(s, Struct) for s in new):
        raise TypeError("a list can only contain structs")
    return replace(node, structs=new)  # type: ignore[arg-type]


def replace_at(design: Design, path: Path, new_nodes: Iterable[Node]) -> Design:
    """Replace the node at ``path`` with ``new_nodes`` (empty to delete) and rebuild upwards.

    Lists left empty are removed from their parent; collections left empty are dropped.
    """
    replacement = tuple(new_nodes)
    for depth in range(len(path) - 1, 0, -1):
        parent = path[depth - 1]
        siblings = [m for m in members(parent) if m != path[depth]]
        siblings.extend(replacement)
        new_parent = with_members(parent, siblings)
        if isinstance(new_parent, Lst) and not new_parent.structs:
            replacement = ()
        else:
            replacement = (new_parent,)
    colls = set(design.collections)
    colls.discard(path[0])  # type: ignore[arg-type]
    for r in replacement:
        if not isinstance(r, Lst):
            raise TypeError("only lists can be collections")
        if r.structs:
            colls.add(r)
    return Design(frozenset(colls))


def kind(path: Path) -> str:
    """``collection`` | ``topdoc`` | ``doc`` | ``list`` for the node at the end of ``path``."""
    node = path[-1]
    if len(path) == 1:
        return "collection"
    if isinstance(node, Struct):
        return "topdoc" if len(path) == 2 else "doc"
    return "list"


# --- relationship paths inside a struct ---------------------------------------------------------
def bfs_parents(er: ERGraph, root: str, rels: Iterable[str]) -> dict[str, tuple[str, str] | None]:
    """BFS over ``rels`` from ``root``: atom -> (relationship name, previous atom).

    Memoised per graph; callers must not mutate the returned dict.
    """
    rels = frozenset(rels)
    return er.memo(("bfs", root, rels), lambda: _bfs(er, root, rels))


def _bfs(er: ERGraph, root: str, rels: frozenset[str]) -> dict[str, tuple[str, str] | None]:
    adj: dict[str, list[tuple[str, str]]] = {}
    for name in sorted(rels):
        r = er.rel(name)
        adj.setdefault(r.a, []).append((name, r.b))
        adj.setdefault(r.b, []).append((name, r.a))
    parents: dict[str, tuple[str, str] | None] = {root: None}
    queue = deque([root])
    while queue:
        cur = queue.popleft()
        for name, nxt in adj.get(cur, []):
            if nxt not in parents:
                parents[nxt] = (name, cur)
                queue.append(nxt)
    return parents


def rel_path(
    parents: dict[str, tuple[str, str] | None], target: str
) -> list[tuple[str, str, str]] | None:
    """[(rel, from, to), ...] from the BFS root to ``target``; ``None`` if unreachable."""
    if target not in parents:
        return None
    out: list[tuple[str, str, str]] = []
    cur = target
    while (step := parents[cur]) is not None:
        rel, prev = step
        out.append((rel, prev, cur))
        cur = prev
    out.reverse()
    return out


def anchor(er: ERGraph, atom: str) -> str:
    """Class atom an atom hangs from: itself for class atoms, the owner for attributes."""
    return er.owner[atom]


def struct_targets(er: ERGraph, s: Struct) -> set[str]:
    """Class atoms a struct must reach from its root through ``s.rels``."""
    targets = {anchor(er, a) for a in s.atoms}
    targets.update(c.root for c in s.structs)
    return targets


def needed_rels(er: ERGraph, s: Struct) -> frozenset[str]:
    """Relationships of ``s`` on a shortest path from the root to something it stores."""
    parents = bfs_parents(er, s.root, s.rels)
    used: set[str] = set()
    for t in struct_targets(er, s):
        path = rel_path(parents, t)
        if path:
            used.update(r for r, _, _ in path)
    for lst in s.lists:
        lp = bfs_parents(er, s.root, s.rels | lst.rels)
        for child in lst.structs:
            path = rel_path(lp, child.root)
            if path:
                used.update(r for r, _, _ in path if r in s.rels)
    return frozenset(used)


def needed_list_rels(er: ERGraph, parent: Struct, lst: Lst) -> frozenset[str]:
    lp = bfs_parents(er, parent.root, parent.rels | lst.rels)
    used: set[str] = set()
    for child in lst.structs:
        path = rel_path(lp, child.root)
        if path:
            used.update(r for r, _, _ in path if r in lst.rels)
    return frozenset(used)


# --- validity (paper Definitions 1-3) -------------------------------------------------------------
class InvalidDesign(ValueError):
    pass


def validate(er: ERGraph, design: Design) -> None:
    """Raise :class:`InvalidDesign` if the design breaks an invariant or loses information."""
    seen_atoms: set[str] = set()
    seen_rels: set[str] = set()
    if not design.collections:
        raise InvalidDesign("design has no collections")
    for path in walk(design):
        node = path[-1]
        if isinstance(node, Lst):
            if not node.structs:
                raise InvalidDesign("empty list")
            roots = [s.root for s in node.structs]
            if len(roots) != len(set(roots)):
                raise InvalidDesign("a list/collection holds two documents with the same root")
            unknown = node.rels - er.rel_by_name.keys()
            if unknown:
                raise InvalidDesign(f"unknown relationships {sorted(unknown)}")
            if len(path) == 1:
                if node.rels:
                    raise InvalidDesign("a collection cannot hold relationships")
            else:
                parent = path[-2]
                assert isinstance(parent, Struct)
                lp = bfs_parents(er, parent.root, parent.rels | node.rels)
                for child in node.structs:
                    if rel_path(lp, child.root) is None:
                        raise InvalidDesign(
                            f"list member {child.root} is not connected to {parent.root}"
                        )
                if node.rels - needed_list_rels(er, parent, node):
                    raise InvalidDesign(f"dangling relationships in list under {parent.root}")
            continue
        # Struct
        if not er.is_class(node.root):
            raise InvalidDesign(f"struct root {node.root} is not a class atom")
        if node.root not in node.atoms:
            raise InvalidDesign(f"struct root {node.root} missing from its atoms")
        unknown_atoms = node.atoms - er.all_atoms
        if unknown_atoms:
            raise InvalidDesign(f"unknown atoms {sorted(unknown_atoms)}")
        unknown = node.rels - er.rel_by_name.keys()
        if unknown:
            raise InvalidDesign(f"unknown relationships {sorted(unknown)}")
        parents = bfs_parents(er, node.root, node.rels)
        for t in struct_targets(er, node):
            if t not in parents:
                raise InvalidDesign(f"{t} has no relationship path to root {node.root}")
        if node.rels - needed_rels(er, node):
            raise InvalidDesign(f"dangling relationships in struct {node.root}")
        seen_atoms |= node.atoms
        # a relationship is only really stored if both of its ends are materialised next to it
        present = set(node.atoms) | {c.root for c in node.structs}
        for lst in node.lists:
            present_l = present | {t.root for t in lst.structs}
            for name in lst.rels:
                r = er.rel(name)
                if r.a in present_l and r.b in present_l:
                    seen_rels.add(name)
        for name in node.rels:
            r = er.rel(name)
            if r.a in present and r.b in present:
                seen_rels.add(name)
    missing_atoms = er.all_atoms - seen_atoms
    missing_rels = set(er.rel_by_name) - seen_rels
    if missing_atoms or missing_rels:
        raise InvalidDesign(
            f"design loses information: atoms={sorted(missing_atoms)} rels={sorted(missing_rels)}"
        )


def is_valid(er: ERGraph, design: Design) -> bool:
    try:
        validate(er, design)
    except InvalidDesign:
        return False
    return True


# --- convenience constructors ------------------------------------------------------------------
def entity_struct(
    er: ERGraph,
    entity_id: str,
    extra_atoms: Iterable[str] = (),
    rels: Iterable[str] = (),
    children: Iterable[Node] = (),
) -> Struct:
    """A struct rooted at ``entity_id`` holding all its attributes."""
    atoms = {entity_id, *er.attributes_of(entity_id), *extra_atoms}
    return Struct(entity_id, frozenset(atoms), frozenset(rels), frozenset(children))


def collection(*structs: Struct) -> Lst:
    return Lst(frozenset(structs))


def design(*collections: Lst) -> Design:
    return Design(frozenset(collections))
