"""Solver service for the Java optimizer.

The optimizer (SolverWriter) writes a GEKKO model to solve.py and then calls
GET /api/v1/resources/books/all, which runs it and returns the miss rate of every
collection and index as JSON.

    pip install flask gekko scipy numpy
    python data/python/API.py          # from any directory

The path of solve.py can be changed with the DOCDESIGN_SOLVER_SCRIPT environment variable.

GEKKO sometimes reports success with impossible miss rates (negative, or above 1). Those
answers, and GEKKO failures, are replaced by the SciPy solver in cache_model.py, run on the JSON
copy of the model that SolverWriter writes next to solve.py:

    pip install flask gekko scipy numpy
"""

import importlib.util
import json
import math
import os
import sys
import traceback

import flask
from flask import jsonify

HERE = os.path.dirname(os.path.abspath(__file__))
SOLVE_PATH = os.environ.get("DOCDESIGN_SOLVER_SCRIPT", os.path.join(HERE, "solve.py"))

sys.path.insert(0, HERE)
import cache_model  # noqa: E402

TOLERANCE = 1e-6

app = flask.Flask(__name__)
app.config["DEBUG"] = False


def _load_solver():
    # imp.load_source was removed in Python 3.12
    spec = importlib.util.spec_from_file_location("docdesign_solve", SOLVE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@app.route("/", methods=["GET"])
def home():
    return "<h1>DocDesign solver service</h1>"


def _valid(rates, names):
    return set(rates) == set(names) and all(
        isinstance(v, (int, float)) and math.isfinite(v) and -TOLERANCE <= v <= 1 + TOLERANCE
        for v in rates.values()
    )


def solve():
    with open(os.path.splitext(SOLVE_PATH)[0] + ".json") as fh:
        spec = json.load(fh)
    names = [c["name"] for c in spec["collections"]] + [
        i["name"] for c in spec["collections"] for i in c["indexes"]
    ]
    try:
        rates = _load_solver().solve_me()
        if _valid(rates, names):
            return {k: min(max(float(v), 0.0), 1.0) for k, v in rates.items()}
        print("GEKKO returned invalid miss rates, using SciPy", file=sys.stderr)
    except Exception:
        traceback.print_exc()
        print("GEKKO failed, using SciPy", file=sys.stderr)
    return cache_model.miss_rates_from_spec(spec)


# (the route name is historical; the Java client calls this URL)
@app.route("/api/v1/resources/books/all", methods=["GET"])
def api_all():
    try:
        return jsonify(solve())
    except Exception:  # no usable answer: let Java use the worst case
        traceback.print_exc()
        return jsonify({"error": "solver failed"}), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("DOCDESIGN_SOLVER_PORT", "5000")))
