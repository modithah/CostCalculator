"""Serialise designs.

Two formats:

* the exact format (``to_dict``/``from_dict``) round-trips a design::

      {"collections": [[{"root": "U_ID", "atoms": ["U_ID", "U_F_NAME"], "rels": [],
                         "children": [{"list": {"rels": ["U_IDandB_ID"], "structs": [...]}}]}]]}

  In ``from_dict``, a struct may omit ``atoms`` (all attributes of the root entity) or use
  ``"+atoms"`` to add atoms (e.g. references) to that default.

* the readable schema (``render``) shows documents like the paper's listings.
"""

from __future__ import annotations

import json
from typing import Any

from docdesign.cost.size import list_name, struct_name
from docdesign.model.design import Design, Lst, Struct, sorted_nodes
from docdesign.model.er import ERGraph


def struct_to_dict(s: Struct) -> dict[str, Any]:
    out: dict[str, Any] = {"root": s.root, "atoms": sorted(s.atoms)}
    if s.rels:
        out["rels"] = sorted(s.rels)
    if s.children:
        out["children"] = [
            {"struct": struct_to_dict(c)} if isinstance(c, Struct) else {"list": list_to_dict(c)}
            for c in sorted_nodes(s.children)
        ]
    return out


def list_to_dict(lst: Lst) -> dict[str, Any]:
    out: dict[str, Any] = {"structs": [struct_to_dict(s) for s in sorted_nodes(lst.structs)]}
    if lst.rels:
        out["rels"] = sorted(lst.rels)
    return out


def to_dict(design: Design) -> dict[str, Any]:
    return {"collections": [[struct_to_dict(s) for s in sorted_nodes(c.structs)] for c in design]}


def struct_from_dict(er: ERGraph | None, d: dict[str, Any]) -> Struct:
    root = d["root"]
    if "atoms" in d:
        atoms = set(d["atoms"])
    else:
        if er is None:
            raise ValueError("an ER graph is needed to default a struct's atoms")
        atoms = {root, *er.attributes_of(root)}
    atoms |= set(d.get("+atoms", ()))
    atoms.add(root)
    children = []
    for c in d.get("children", ()):
        if "struct" in c:
            children.append(struct_from_dict(er, c["struct"]))
        elif "list" in c:
            children.append(list_from_dict(er, c["list"]))
        else:
            raise ValueError(f"child must be {{'struct': ...}} or {{'list': ...}}, got {c}")
    return Struct(root, frozenset(atoms), frozenset(d.get("rels", ())), frozenset(children))


def list_from_dict(er: ERGraph | None, d: dict[str, Any]) -> Lst:
    return Lst(
        frozenset(struct_from_dict(er, s) for s in d["structs"]), frozenset(d.get("rels", ()))
    )


def from_dict(d: dict[str, Any], er: ERGraph | None = None) -> Design:
    return Design(
        frozenset(
            Lst(frozenset(struct_from_dict(er, s) for s in coll)) for coll in d["collections"]
        )
    )


def dumps(design: Design) -> str:
    return json.dumps(to_dict(design), indent=2)


def loads(text: str, er: ERGraph | None = None) -> Design:
    return from_dict(json.loads(text), er)


# --- readable rendering -------------------------------------------------------------------------
def _render_struct(er: ERGraph, s: Struct) -> dict[str, Any]:
    out: dict[str, Any] = {}
    order = [s.root, *[a for a, _ in er.entity(s.root).attributes]]
    for atom in sorted(
        s.atoms, key=lambda a: (a not in order, order.index(a) if a in order else 0, a)
    ):
        out[atom] = er.atom_size[atom]
    for child in sorted_nodes(s.children):
        if isinstance(child, Struct):
            out[struct_name(er, child)] = _render_struct(er, child)
        else:
            out[list_name(er, child)] = [_render_struct(er, t) for t in sorted_nodes(child.structs)]
    return out


def document_name(er: ERGraph, s: Struct) -> str:
    """Descriptive name of a top-level document type.

    The root entity, then (hyphen-joined, in schema order) every other entity whose data the
    document stores, whether embedded, in a list or flattened: ``PRODUCT-BID-COMMENT``.
    References (foreign keys) of a complete document are not part of the name. A document that
    lacks some of its root's attributes is a partition: a link-only one is named after what it
    references (``USER_REFS_REGION``), any other one is marked ``_PART``.
    """
    with_data: set[str] = set()
    refs: set[str] = set()

    def visit(node: Struct | Lst) -> None:
        if isinstance(node, Lst):
            for t in node.structs:
                visit(t)
            return
        if node is not s:
            with_data.add(node.root)
        for a in node.atoms:
            owner = er.owner[a]
            if a != owner:
                with_data.add(owner)
            elif owner != node.root:
                refs.add(owner)
        for c in node.children:
            visit(c)

    visit(s)
    order = {e: i for i, e in enumerate(er.entity_ids)}
    others = sorted(with_data - {s.root}, key=order.__getitem__)
    name = "-".join(er.label(e) for e in (s.root, *others))
    own_attrs = er.attributes_of(s.root)
    if own_attrs <= s.atoms:
        return name
    ref_only = sorted(refs - {s.root}, key=order.__getitem__)
    if not others and ref_only:
        return name + "_REFS_" + "_".join(er.label(e) for e in ref_only)
    return name + "_PART"


def collection_name(er: ERGraph, coll: Lst) -> str:
    """Document names of the collection, ``+``-joined for heterogeneous collections."""
    return "+".join(sorted(document_name(er, s) for s in coll.structs))


def collection_names(er: ERGraph, design: Design) -> list[str]:
    """Unique names for the collections of ``design`` (in iteration order)."""
    names = [collection_name(er, c) for c in design]
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if names.count(n) == 1 else f"{n}_{seen[n]}")
    return out


def render(er: ERGraph, design: Design) -> dict[str, Any]:
    """Readable schema: ``{collection: document | [documents]}`` with atom sizes as values."""
    out: dict[str, Any] = {}
    for coll, name in zip(design, collection_names(er, design), strict=True):
        docs = [_render_struct(er, s) for s in sorted_nodes(coll.structs)]
        out[name] = docs[0] if len(docs) == 1 else docs
    return out
