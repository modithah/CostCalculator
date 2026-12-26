"""Streamlit front end: ``uv run --extra ui streamlit run src/docdesign/ui/app.py``."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from docdesign.cost.objectives import Settings, Weights, bounds, evaluate
from docdesign.model.design import validate
from docdesign.model.design_io import collection_names, dumps, loads, render
from docdesign.model.er import er_from_dict
from docdesign.model.workload import workload_from_dict
from docdesign.search.shotgun import SearchConfig, shotgun
from docdesign.transform.ops import DEFAULT_OPS

DATA = Path(__file__).resolve().parents[3] / "data"

st.set_page_config(page_title="DocDesign", layout="wide")
st.title("DocDesign: document-store schema design")
st.caption("Multicriteria shotgun hill climbing over document designs (KAIS 2023, rewritten).")


def _load(upload, default: Path) -> dict:
    if upload is not None:
        return json.loads(upload.getvalue())
    return json.loads(default.read_text())


with st.sidebar:
    st.header("Inputs")
    schema_up = st.file_uploader("ER schema (JSON)", type="json")
    workload_up = st.file_uploader("Workload (JSON)", type="json")
    if schema_up is None or workload_up is None:
        st.info("Using the bundled RUBiS example for missing inputs.")
    st.header("Weights")
    wq = st.slider("Query cost", 0.0, 1.0, 0.7, 0.05)
    ws = st.slider("Storage", 0.0, 1.0, 0.2, 0.05)
    wd = st.slider("Depth", 0.0, 1.0, 0.05, 0.05)
    wh = st.slider("Heterogeneity", 0.0, 1.0, 0.05, 0.05)
    st.header("Search")
    patience = st.number_input("Non-improving restarts (N)", 1, 200, 15)
    seed = st.number_input("Seed", 0, 1_000_000, 0)
    ops = st.multiselect("Moves", DEFAULT_OPS, default=list(DEFAULT_OPS))
    legacy = st.checkbox("Legacy (Java-compatible) cost model", value=False)
    run = st.button("Optimise", type="primary")

try:
    er = er_from_dict(_load(schema_up, DATA / "rubis.json"))
    wl = workload_from_dict(_load(workload_up, DATA / "workload.json"), er)
except (ValueError, KeyError, json.JSONDecodeError) as exc:
    st.error(f"Invalid input: {exc}")
    st.stop()

settings = Settings(weights=Weights(wq, ws, wd, wh), legacy=legacy)
tab_opt, tab_eval = st.tabs(["Optimise", "Evaluate a design"])


def show(ev, design) -> None:
    cols = st.columns(5)
    cols[0].metric("Loss", f"{ev.loss:.5f}")
    cols[1].metric("Query cost", f"{ev.query_cost:.3f}")
    cols[2].metric("Storage", f"{ev.storage / 1e6:,.1f} MB")
    cols[3].metric("Depth", f"{ev.depth:.2f}")
    cols[4].metric("Heterogeneity", f"{ev.heterogeneity:.2f}")
    if ev.out_of_scope:
        st.warning(f"Out of the cost model's scope: {ev.out_of_scope}")
    left, right = st.columns(2)
    with left:
        st.subheader("Design")
        st.json(render(er, design))
        st.download_button("Download design JSON", dumps(design), "design.json", "application/json")
    with right:
        st.subheader("Per-query cost")
        if ev.per_query:
            st.bar_chart(
                pd.DataFrame({"query": [q.name for q in wl], "cost": ev.per_query}).set_index(
                    "query"
                )
            )
        st.subheader("Collections")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "collection": name,
                        "documents": s.doc_count,
                        "avg doc bytes": round(s.avg_doc_size, 1),
                        "MB": round(s.size / 1e6, 2),
                    }
                    # ev.stats follows the design's collection order, like the names
                    for name, s in zip(collection_names(er, design), ev.stats, strict=True)
                ]
            ),
            hide_index=True,
        )


with tab_opt:
    if run:
        if not ops:
            st.error("Select at least one move.")
            st.stop()
        cfg = SearchConfig(
            settings=settings, patience=int(patience), seed=int(seed), ops=tuple(ops)
        )
        progress = st.empty()
        rows: list[dict] = []

        def on_climb(c, best) -> None:
            rows.append({"restart": c.restart, "climb loss": c.loss, "best loss": best.loss})
            progress.line_chart(pd.DataFrame(rows).set_index("restart"))

        with st.spinner("Searching..."):
            result = shotgun(er, wl, cfg, on_climb=on_climb)
        st.success(
            f"{len(result.climbs)} restarts, {result.evaluations} designs evaluated "
            f"in {result.seconds:.1f}s"
        )
        show(result.evaluation, result.design)
        with st.expander("Moves of the best climb"):
            best = min(result.climbs, key=lambda c: c.loss)
            st.write(best.moves)
    else:
        st.write("Set the weights and press **Optimise**.")

with tab_eval:
    up = st.file_uploader(
        "Design JSON (as written by `docdesign optimize --out`)", type="json", key="design"
    )
    if up is not None:
        try:
            d = loads(up.getvalue().decode(), er)
            validate(er, d)
        except ValueError as exc:
            st.error(f"Invalid design: {exc}")
        else:
            show(evaluate(er, wl, d, settings, bounds(er, wl, legacy)), d)
