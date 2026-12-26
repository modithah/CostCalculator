"""One-off: turn the prototype's generated GEKKO ``solve.py`` into a JSON fixture.

Usage (needs ``gekko`` in a throwaway environment, not a project dependency)::

    python tests/golden/make_solver_fixture.py path/to/solve.py > tests/golden/solver_rubis.json
"""

import importlib.util
import json
import re
import sys

src_path = sys.argv[1]
with open(src_path) as fh:
    text = fh.read()


def num(name: str) -> float:
    m = re.search(rf"^\s*{re.escape(name)}\s*=\s*([0-9.Ee+-]+)\s*$", text, re.M)
    if not m:
        raise KeyError(name)
    return float(m.group(1))


cols = []
for c in sorted(
    set(re.findall(r"^\s*(collection_\d+)_size\s*=", text, re.M)),
    key=lambda s: int(s.split("_")[1]),
):
    idx = []
    for i in sorted(
        set(re.findall(rf"^\s*({c}_index_\d+)_mult\s*=", text, re.M)),
        key=lambda s: int(s.rsplit("_", 1)[1]),
    ):
        primary = re.search(rf"^\s*{i}_leaf\s*=.*primary_idx", text, re.M) is not None
        idx.append(
            {
                "name": i,
                "primary": primary,
                "mult": num(f"{i}_mult"),
                "distinct": num(f"{i}_distinct"),
                "freq": num(f"{i}_freq"),
            }
        )
    cols.append(
        {
            "name": c,
            "doc_size": num(f"{c}_size"),
            "count": num(f"{c}_count"),
            "freq": num(f"{c}_freq"),
            "indexes": idx,
        }
    )

spec = importlib.util.spec_from_file_location("solve_orig", src_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
expected = mod.solve_me()
json.dump({"memory": num("M"), "collections": cols, "expected": expected}, sys.stdout, indent=1)
