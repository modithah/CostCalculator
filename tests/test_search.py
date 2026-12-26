import json
import subprocess
import sys

from typer.testing import CliRunner

from docdesign.cli import app
from docdesign.cost.objectives import Settings, Weights, evaluate
from docdesign.model.design import validate
from docdesign.search.shotgun import SearchConfig, shotgun
from tests.conftest import DATA, FIXTURES, ROOT

FAST = SearchConfig(patience=3, seed=1)


def test_search_improves_on_random_starts(rubis, rubis_wl):
    r = shotgun(rubis, rubis_wl, FAST)
    validate(rubis, r.design)
    assert all(c.loss <= c.start_loss for c in r.climbs)
    assert r.evaluation.loss == min(c.loss for c in r.climbs)
    history = [best for _, _, best in r.history]
    assert history == sorted(history, reverse=True)
    assert r.evaluation.unanswerable == []


def test_search_beats_paper_reference_designs(rubis, rubis_wl, fixture_design):
    r = shotgun(rubis, rubis_wl, SearchConfig(seed=1))
    for name in ("table7", "listing1"):
        assert r.evaluation.loss <= evaluate(rubis, rubis_wl, fixture_design(name)).loss


def test_storage_only_weights_avoid_redundancy(rubis, rubis_wl):
    cfg = SearchConfig(settings=Settings(weights=Weights(0, 1, 0, 0)), patience=5, seed=2)
    r = shotgun(rubis, rubis_wl, cfg)
    assert r.evaluation.storage < 1.15 * rubis.raw_size()


def test_parallel_matches_serial(rubis, rubis_wl):
    serial = shotgun(rubis, rubis_wl, FAST)
    parallel = shotgun(rubis, rubis_wl, SearchConfig(patience=3, seed=1, workers=2))
    assert serial.design == parallel.design
    assert [c.loss for c in serial.climbs] == [c.loss for c in parallel.climbs]


def test_deterministic_across_hash_seeds():
    code = (
        "from docdesign.model.er import load_er; from docdesign.model.workload import "
        "load_workload; from docdesign.search.shotgun import shotgun, SearchConfig; "
        "from docdesign.model.design_io import dumps; "
        f"er = load_er({str(DATA / 'rubis.json')!r}); "
        f"wl = load_workload({str(DATA / 'workload.json')!r}, er); "
        "print(dumps(shotgun(er, wl, SearchConfig(patience=2, seed=4)).design))"
    )
    outs = {
        subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={"PYTHONHASHSEED": h, "PATH": ""},
            cwd=ROOT,
        ).stdout
        for h in ("1", "2")
    }
    assert len(outs) == 1


runner = CliRunner()


def test_cli_evaluate():
    res = runner.invoke(
        app,
        [
            "evaluate",
            str(DATA / "rubis.json"),
            str(DATA / "workload.json"),
            "--design",
            str(FIXTURES / "table7.json"),
        ],
    )
    assert res.exit_code == 0, res.output
    out = json.loads(res.output)
    assert out["objectives"]["storage"] == 1_397_000_000
    assert set(out["design"]) == {"USER-REGION", "PRODUCT-BID-COMMENT"}
    assert [c["name"] for c in out["collections"]] == list(out["design"])


def test_cli_optimize_roundtrip(tmp_path):
    design_file = tmp_path / "best.json"
    res = runner.invoke(
        app,
        [
            "optimize",
            str(DATA / "rubis.json"),
            str(DATA / "workload.json"),
            "--patience",
            "2",
            "--quiet",
            "--out",
            str(design_file),
        ],
    )
    assert res.exit_code == 0, res.output
    loss = json.loads(res.output)["loss"]
    res2 = runner.invoke(
        app,
        [
            "evaluate",
            str(DATA / "rubis.json"),
            str(DATA / "workload.json"),
            "--design",
            str(design_file),
        ],
    )
    assert json.loads(res2.output)["loss"] == loss


def test_cli_random_and_workload():
    res = runner.invoke(app, ["random", str(DATA / "rubis.json"), "--seed", "3"])
    assert res.exit_code == 0 and json.loads(res.output)["collections"]
    res = runner.invoke(app, ["random-workload", str(DATA / "synthetic" / "10.json")])
    assert len(json.loads(res.output)["queries"]) == 10


def test_cli_rejects_unknown_moves():
    res = runner.invoke(
        app,
        ["optimize", str(DATA / "rubis.json"), str(DATA / "workload.json"), "--ops", "teleport"],
    )
    assert res.exit_code != 0
