"""Design transformations (paper Sect. 5.2, Appendix B) and neighbour generation.

The seven paper transformations:

``union``      merge two sibling lists/collections into one (heterogeneous) list/collection
``segregate``  move one document type out of a heterogeneous list/collection into its own
``embed``      move a document into a sibling document that references it
``split``      copy (or move) the part of a document hanging from a referenced entity into a new
               sibling document; the original keeps a reference when moving
``nest``       turn the part of a document hanging from a referenced entity into an embedded doc
``group``      wrap an embedded document into a list (array of documents)
``flatten``    remove a list or an embedded document and let the parent absorb its content

Two composite moves are added because hill climbing evaluates one step at a time, and the
intermediate heterogeneous collection is almost always worse than both ends:

``embed_collection``  union + embed: embed a single-document collection into a document of
                      another collection that references it (``copy=True`` keeps the original)
``split_out``         split + segregate: split straight into a new collection

and one move the paper's algebra lacks, without which redundancy created by the random start or
by a ``copy`` move can never be removed again:

``drop``              remove a document, list or reference that is stored elsewhere as well

Every move is applied to an immutable design, relationships no longer needed by the touched
hyperedges are pruned, and the result is kept only if it is still valid (paper Def. 1-3).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import combinations

from docdesign.model.design import (
    Design,
    InvalidDesign,
    Lst,
    Struct,
    bfs_parents,
    key,
    members,
    needed_list_rels,
    needed_rels,
    rel_path,
    replace_at,
    sorted_nodes,
    validate,
    walk,
)
from docdesign.model.er import ERGraph


@dataclass(frozen=True)
class Move:
    op: str
    detail: str
    design: Design

    def __str__(self) -> str:
        return f"{self.op}({self.detail})"


# --- helpers ----------------------------------------------------------------------------------
def prune(er: ERGraph, s: Struct) -> Struct:
    """Drop relationships of ``s`` (and of its direct lists) that no longer connect anything."""
    lists = {lst: replace(lst, rels=needed_list_rels(er, s, lst)) for lst in s.lists}
    children = frozenset(lists.get(c, c) for c in s.children)  # type: ignore[arg-type]
    s = replace(s, children=children)
    return replace(s, rels=needed_rels(er, s))


def _subtree(er: ERGraph, s: Struct, r: str) -> tuple[frozenset[str], frozenset[str], frozenset]:
    """Atoms, relationships and child structs of ``s`` that hang from class atom ``r``.

    Uses the BFS tree from ``s.root`` over ``s.rels``. ``r`` itself is included in the atoms;
    the relationships on the path from the root to ``r`` are not.
    """
    parents = bfs_parents(er, s.root, s.rels)
    if r not in parents:
        return frozenset(), frozenset(), frozenset()

    def under(atom: str) -> bool:
        path = rel_path(parents, atom)
        return path is not None and (atom == r or any(dst == r for _, _, dst in path))

    atoms = frozenset(a for a in s.atoms if under(er.owner[a]))
    children = frozenset(c for c in s.structs if c.root != r and under(c.root))
    rels: set[str] = set()
    for target in [er.owner[a] for a in atoms] + [c.root for c in children]:
        path = rel_path(parents, target) or []
        below = False
        for rel, _src, dst in path:
            if below:
                rels.add(rel)
            if dst == r:
                below = True
    return atoms | {r}, frozenset(rels), children


def _label(er: ERGraph, node: Struct | Lst) -> str:
    if isinstance(node, Struct):
        return er.label(node.root)
    return "[" + ",".join(sorted(er.label(s.root) for s in node.structs)) + "]"


def _swap_children(s: Struct, remove: tuple, add: tuple) -> Struct:
    return replace(s, children=(s.children - frozenset(remove)) | frozenset(add))


# --- the transformations ------------------------------------------------------------------------
def union_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    colls = list(d)
    for a, b in combinations(colls, 2):
        merged = Lst(a.structs | b.structs)
        new = Design((d.collections - {a, b}) | {merged})
        yield Move("union", f"{_label(er, a)}+{_label(er, b)}", new)
    for path in walk(d):
        s = path[-1]
        if isinstance(s, Struct) and len(s.lists) >= 2:
            for a, b in combinations(sorted_nodes(s.lists), 2):
                merged = Lst(a.structs | b.structs, a.rels | b.rels)
                new_s = prune(er, _swap_children(s, (a, b), (merged,)))
                yield Move(
                    "union",
                    f"{_label(er, a)}+{_label(er, b)} in {_label(er, s)}",
                    replace_at(d, path, (new_s,)),
                )


def segregate_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    for path in walk(d):
        lst = path[-1]
        if not isinstance(lst, Lst) or len(lst.structs) < 2:
            continue
        for s in sorted_nodes(lst.structs):
            if len(path) == 1:  # collection
                rest = Lst(lst.structs - {s})
                new = Design((d.collections - {lst}) | {rest, Lst(frozenset({s}))})
                yield Move("segregate", f"{_label(er, s)} out of {_label(er, lst)}", new)
                continue
            parent = path[-2]
            assert isinstance(parent, Struct)
            lp = bfs_parents(er, parent.root, parent.rels | lst.rels)
            own = frozenset(r for r, _, _ in rel_path(lp, s.root) or [] if r in lst.rels)
            rest = Lst(lst.structs - {s}, lst.rels)
            alone = Lst(frozenset({s}), own)
            new_p = prune(er, _swap_children(parent, (lst,), (rest, alone)))
            yield Move(
                "segregate",
                f"{_label(er, s)} out of {_label(er, lst)}",
                replace_at(d, path[:-1], (new_p,)),
            )


def _embed_into(er: ERGraph, p: Struct, c: Struct) -> Struct:
    return prune(er, replace(p, atoms=p.atoms - {c.root}, children=p.children | {c}))


def embed_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    """Embed a document into a sibling document that references its root."""
    for path in walk(d):
        container = path[-1]
        sibs = sorted_nodes(container.structs)
        if len(sibs) < 2:
            continue
        for p in sibs:
            for c in sibs:
                if c is p or c.root == p.root or c.root not in p.atoms:
                    continue
                new_p = _embed_into(er, p, c)
                if isinstance(container, Lst):
                    new_c = Lst((container.structs - {p, c}) | {new_p}, container.rels)
                    if len(path) == 1:
                        new = Design((d.collections - {container}) | {new_c})
                    else:
                        parent = path[-2]
                        assert isinstance(parent, Struct)
                        new_parent = prune(er, _swap_children(parent, (container,), (new_c,)))
                        new = replace_at(d, path[:-1], (new_parent,))
                else:
                    new_container = prune(er, _swap_children(container, (p, c), (new_p,)))
                    new = replace_at(d, path, (new_container,))
                yield Move("embed", f"{_label(er, c)} into {_label(er, p)}", new)


def embed_collection_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    """Composite union+embed across collections (optionally keeping the original copy)."""
    colls = list(d)
    for src in colls:
        if len(src.structs) != 1:
            continue
        (c,) = tuple(src.structs)
        for path in walk(d):
            p = path[-1]
            if path[0] == src or not isinstance(p, Struct) or c.root not in p.atoms:
                continue
            if c.root == p.root:
                continue
            new_p = _embed_into(er, p, c)
            embedded = replace_at(d, path, (new_p,))
            moved = Design(embedded.collections - {src})
            yield Move("embed_collection", f"{_label(er, c)} into {_label(er, p)}", moved)
            yield Move(
                "embed_collection", f"copy of {_label(er, c)} into {_label(er, p)}", embedded
            )


def group_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    for path in walk(d):
        p = path[-1]
        if not isinstance(p, Struct):
            continue
        parents = bfs_parents(er, p.root, p.rels)
        for c in sorted_nodes(p.structs):
            rels = frozenset(r for r, _, _ in rel_path(parents, c.root) or [])
            new_p = prune(er, _swap_children(p, (c,), (Lst(frozenset({c}), rels),)))
            yield Move(
                "group", f"{_label(er, c)} in {_label(er, p)}", replace_at(d, path, (new_p,))
            )


def flatten_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    for path in walk(d):
        p = path[-1]
        if not isinstance(p, Struct):
            continue
        for child in members(p):
            if isinstance(child, Lst):
                new_p = replace(
                    p, rels=p.rels | child.rels, children=(p.children - {child}) | child.structs
                )
                what = f"list {_label(er, child)}"
            else:
                new_p = replace(
                    p,
                    atoms=p.atoms | child.atoms,
                    rels=p.rels | child.rels,
                    children=(p.children - {child}) | child.children,
                )
                what = f"doc {_label(er, child)}"
            yield Move(
                "flatten", f"{what} in {_label(er, p)}", replace_at(d, path, (prune(er, new_p),))
            )


def _carve(er: ERGraph, p: Struct, r: str) -> tuple[Struct, Struct] | None:
    """Split ``p`` at referenced entity ``r``: (p without r's subtree but with r, new struct)."""
    atoms, rels, children = _subtree(er, p, r)
    if not atoms or (atoms == {r} and not children):
        return None
    new = Struct(r, atoms, rels, children)
    rest = replace(
        p, atoms=(p.atoms - atoms) | {r}, rels=p.rels - rels, children=p.children - children
    )
    return prune(er, rest), prune(er, new)


def nest_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    for path in walk(d):
        p = path[-1]
        if not isinstance(p, Struct):
            continue
        for r in sorted(a for a in p.atoms if er.is_class(a) and a != p.root):
            carved = _carve(er, p, r)
            if carved is None:
                continue
            rest, new = carved
            new_p = prune(er, replace(rest, atoms=rest.atoms - {r}, children=rest.children | {new}))
            yield Move("nest", f"{er.label(r)} in {_label(er, p)}", replace_at(d, path, (new_p,)))


def split_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    """Split at a referenced entity, into the same container or (``split_out``) a new collection.

    ``move`` keeps only a reference in the original, ``copy`` keeps the original untouched.
    """
    for path in walk(d):
        p = path[-1]
        if not isinstance(p, Struct) or len(path) < 2:
            continue
        container = path[-2]
        for r in sorted(a for a in p.atoms if er.is_class(a) and a != p.root):
            carved = _carve(er, p, r)
            if carved is None:
                continue
            rest, new = carved
            for mode, kept in (("move", rest), ("copy", p)):
                detail = f"{mode} {er.label(r)} from {_label(er, p)}"
                # new collection
                with_kept = replace_at(d, path, (kept,)) if kept != p else d
                yield Move(
                    "split_out", detail, Design(with_kept.collections | {Lst(frozenset({new}))})
                )
                # same container (heterogeneous list/collection or sibling embedded doc)
                if isinstance(container, Lst):
                    sib = Lst((container.structs - {p}) | {kept, new}, container.rels)
                    if len(path) == 2:
                        same = Design((d.collections - {container}) | {sib})
                    else:
                        gp = path[-3]
                        assert isinstance(gp, Struct)
                        same = replace_at(
                            d, path[:-2], (prune(er, _swap_children(gp, (container,), (sib,))),)
                        )
                else:
                    same = replace_at(
                        d, path[:-1], (prune(er, _swap_children(container, (p,), (kept, new))),)
                    )
                yield Move("split", detail, same)


def drop_moves(er: ERGraph, d: Design) -> Iterator[Move]:
    """Remove a redundant collection, document, list or reference (inverse of ``copy`` moves).

    Only kept when the design is still valid, i.e. the removed data is stored elsewhere.
    """
    for path in walk(d):
        node = path[-1]
        label = _label(er, node)
        if len(path) == 1:
            if len(d.collections) > 1:
                yield Move("drop", f"collection {label}", Design(d.collections - {node}))
        elif isinstance(path[-2], Struct):
            parent = path[-2]
            new_p = prune(er, replace(parent, children=parent.children - {node}))
            yield Move(
                "drop",
                f"{'list' if isinstance(node, Lst) else 'doc'} {label}",
                replace_at(d, path[:-1], (new_p,)),
            )
        elif len(path) == 2:  # top-level document of a collection
            yield Move("drop", f"doc {label}", replace_at(d, path, ()))
        else:  # document inside a nested list
            lst, gp = path[-2], path[-3]
            assert isinstance(lst, Lst) and isinstance(gp, Struct)
            rest = Lst(lst.structs - {node}, lst.rels)  # type: ignore[arg-type]
            kids = (gp.children - {lst}) | ({rest} if rest.structs else set())
            yield Move(
                "drop",
                f"doc {label}",
                replace_at(d, path[:-2], (prune(er, replace(gp, children=kids)),)),
            )
        if isinstance(node, Struct):
            for a in sorted(x for x in node.atoms if er.is_class(x) and x != node.root):
                s2 = prune(er, replace(node, atoms=node.atoms - {a}))
                yield Move("drop", f"ref {er.label(a)} in {label}", replace_at(d, path, (s2,)))


GENERATORS = {
    "union": union_moves,
    "segregate": segregate_moves,
    "embed": embed_moves,
    "embed_collection": embed_collection_moves,
    "split": split_moves,  # also yields split_out
    "nest": nest_moves,
    "group": group_moves,
    "flatten": flatten_moves,
    "drop": drop_moves,
}

PAPER_OPS = ("union", "segregate", "embed", "split", "nest", "group", "flatten")
DEFAULT_OPS = (*PAPER_OPS, "embed_collection", "split_out", "drop")


def neighbours(er: ERGraph, d: Design, ops: tuple[str, ...] = DEFAULT_OPS) -> Iterator[Move]:
    """All distinct valid designs one move away from ``d`` (deterministic order)."""
    seen = {d}
    wanted = set(ops)
    for name, gen in GENERATORS.items():
        if name not in wanted and not (name == "split" and "split_out" in wanted):
            continue
        for move in gen(er, d):
            if move.op not in wanted or move.design in seen:
                continue
            seen.add(move.design)
            try:
                validate(er, move.design)
            except InvalidDesign:
                continue
            yield move


__all__ = ["DEFAULT_OPS", "PAPER_OPS", "Move", "key", "neighbours", "prune"]
