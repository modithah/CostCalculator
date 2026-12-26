"""Command line interface: ``docdesign optimize | evaluate | random | random-workload``."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Annotated

import typer

from docdesign.cost.cache import DEFAULT_MEMORY
from docdesign.cost.objectives import Evaluation, Settings, Weights, bounds, evaluate
from docdesign.generate.random import random_design
from docdesign.model.design import Design, validate
from docdesign.model.design_io import collection_names, dumps, loads, render
from docdesign.model.er import ERGraph, load_er
from docdesign.model.workload import load_workload
from docdesign.search.shotgun import SearchConfig, shotgun
from docdesign.transform.ops import DEFAULT_OPS, GENERATORS

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Automated multicriteria database design for document stores.",
)

SchemaArg = Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="ER schema JSON")]
WorkloadArg = Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Workload JSON")]
WeightsOpt = Annotated[
    str, typer.Option(help="Weights of query cost, storage, depth, heterogeneity")
]
LegacyOpt = Annotated[
    bool, typer.Option(help="Reproduce the Java prototype's cost model, including its known bugs")
]
MemoryOpt = Annotated[float, typer.Option(help="Cache size in bytes")]


def _settings(weights: str, legacy: bool, memory: float) -> Settings:
    return Settings(weights=Weights.parse(weights), legacy=legacy, memory=memory)


def _report(er: ERGraph, design: Design, ev: Evaluation, workload_names: list[str]) -> dict:
    return {
        "loss": ev.loss,
        "objectives": ev.objectives(),
        "collections": [
            {
                "name": name,
                "roots": [er.label(r) for r in st.roots],
                "size": st.size,
                "documents": st.doc_count,
                "avg_doc_size": st.avg_doc_size,
            }
            for name, st in zip(collection_names(er, design), ev.stats, strict=True)
        ],
        "query_costs": dict(zip(workload_names, ev.per_query, strict=False)),
        "out_of_scope": ev.out_of_scope,
        "unanswerable_queries": ev.unanswerable,
    }


@app.command()
def optimize(
    schema: SchemaArg,
    workload: WorkloadArg,
    weights: WeightsOpt = "0.7,0.2,0.05,0.05",
    patience: Annotated[int, typer.Option(help="Stop after N restarts without improvement")] = 15,
    seed: Annotated[int, typer.Option(help="Random seed (restart i uses seed + i)")] = 0,
    workers: Annotated[int, typer.Option(help="Worker processes (0 = all CPUs)")] = 1,
    ops: Annotated[str, typer.Option(help="Comma-separated moves to use")] = ",".join(DEFAULT_OPS),
    p_skip: Annotated[float, typer.Option(help="Skip probability of the random generator")] = 0.25,
    legacy: LegacyOpt = False,
    memory: MemoryOpt = DEFAULT_MEMORY,
    out: Annotated[Path | None, typer.Option(help="Write the exact design JSON here")] = None,
    quiet: Annotated[bool, typer.Option(help="Do not print progress")] = False,
) -> None:
    """Search for a near-optimal design with shotgun hill climbing."""
    er = load_er(schema)
    wl = load_workload(workload, er)
    op_list = tuple(o.strip() for o in ops.split(",") if o.strip())
    valid_ops = set(GENERATORS) | {"split_out"}
    if bad := [o for o in op_list if o not in valid_ops]:
        raise typer.BadParameter(f"unknown moves {bad}; choose from {sorted(valid_ops)}")
    cfg = SearchConfig(
        settings=_settings(weights, legacy, memory),
        patience=patience,
        seed=seed,
        workers=workers,
        ops=op_list,
        p_skip=p_skip,
    )

    def progress(c, best) -> None:
        if not quiet:
            typer.echo(
                f"restart {c.restart:3d}: {c.start_loss:.5f} -> {c.loss:.5f} "
                f"in {c.steps:2d} steps   best {best.loss:.5f}",
                err=True,
            )

    result = shotgun(er, wl, cfg, on_climb=progress)
    if out:
        out.write_text(dumps(result.design) + "\n")
    report = _report(er, result.design, result.evaluation, [q.name for q in wl])
    report["search"] = {
        "restarts": len(result.climbs),
        "evaluations": result.evaluations,
        "seconds": round(result.seconds, 2),
    }
    best_climb = min(result.climbs, key=lambda c: c.loss)
    report["moves"] = best_climb.moves
    report["design"] = render(er, result.design)
    typer.echo(json.dumps(report, indent=2))


@app.command("evaluate")
def evaluate_cmd(
    schema: SchemaArg,
    workload: WorkloadArg,
    design: Annotated[Path, typer.Option(exists=True, dir_okay=False, help="Design JSON")],
    weights: WeightsOpt = "0.7,0.2,0.05,0.05",
    legacy: LegacyOpt = False,
    memory: MemoryOpt = DEFAULT_MEMORY,
) -> None:
    """Evaluate a given design."""
    er = load_er(schema)
    wl = load_workload(workload, er)
    d = loads(design.read_text(), er)
    validate(er, d)
    settings = _settings(weights, legacy, memory)
    ev = evaluate(er, wl, d, settings, bounds(er, wl, legacy))
    report = _report(er, d, ev, [q.name for q in wl])
    report["design"] = render(er, d)
    typer.echo(json.dumps(report, indent=2))


@app.command("random")
def random_cmd(
    schema: SchemaArg,
    seed: Annotated[int, typer.Option()] = 0,
    p_skip: Annotated[float, typer.Option()] = 0.25,
    readable: Annotated[bool, typer.Option(help="Print the readable schema")] = False,
) -> None:
    """Print a random valid design."""
    er = load_er(schema)
    d = random_design(er, random.Random(seed), p_skip)
    typer.echo(json.dumps(render(er, d), indent=2) if readable else dumps(d))


@app.command("random-workload")
def random_workload(
    schema: SchemaArg,
    queries: Annotated[int, typer.Option(help="Number of queries (default: one per entity)")] = 0,
    seed: Annotated[int, typer.Option()] = 0,
) -> None:
    """Equiprobable random queries (as in the paper's scalability experiment)."""
    er = load_er(schema)
    rng = random.Random(seed)
    n = queries or len(er.entities)
    out = []
    for i in range(n):
        start = rng.choice(er.entity_ids)
        # walk a few relationships from the selection entity and project what we reach
        reached, cur = [start], start
        for _ in range(rng.randint(0, 2)):
            rels = er.rels_of(cur)
            if not rels:
                break
            cur = rng.choice(rels).other(cur)
            if cur not in reached:
                reached.append(cur)
        proj: list[str] = []
        for e in reached:
            attrs = sorted(er.attributes_of(e))
            proj.append(e)
            proj.extend(rng.sample(attrs, k=min(len(attrs), rng.randint(1, 2))))
        out.append(
            {
                "name": f"q{i}",
                "frequency": 1.0 / n,
                "selectName": start,
                "projections": [p for p in proj if p != start],
            }
        )
    typer.echo(json.dumps({"queries": out}, indent=2))


if __name__ == "__main__":  # pragma: no cover
    app()
