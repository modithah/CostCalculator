"""Dev-only reference: a line-for-line Python port of the Java ``SolverWriter`` code generator.

It emits the same GEKKO program the prototype wrote to ``data/python/solve.py`` so the SciPy
solver can be compared against GEKKO on arbitrary inputs. Run with a throwaway venv that has
``gekko``::

    python tests/golden/gekko_codegen.py N_CASES SEED > tests/golden/solver_random.json
"""

import itertools
import json
import random
import sys


def generate(cols, memory):
    L = []
    p = L.append
    p("from gekko import GEKKO\nimport math\ndef solve_me():")
    p(" m = GEKKO(remote=False)")
    for line in [
        "dinternal=22",
        "idsize=12",
        "dmeta=6",
        "dB = 4096*8",
        "dfill=1",
        "dBint = 4096",
        "dfillint=.75",
        "iinternal=22",
        "imeta=30",
        "iB = 4096*8",
        "ifill=1",
        "iBint = 4096*4",
        "ifillint=.75",
        "primary_idx = math.floor((ifill*iB-imeta) / 15)",
        "secondary_idx = math.floor((ifill*iB-imeta) / 8)",
        f"M= {memory}",
    ]:
        p(" " + line)
    C, P, S = [], [], []
    for c in cols:
        n = c["name"]
        C.append(n)
        p(f" {n}_size = {c['doc_size']}")
        p(f" {n}_count = {c['count']}")
        p(f" {n}_freq = {c['freq']}")
        p(f" {n}_docs = math.floor((dfill*dB-dmeta) / {n}_size)")
        p(f" {n}_leaf = {n}_count / {n}_docs")
        p(f" {n}_internal = {n}_leaf * dinternal / ( dfillint * dBint - dmeta)")
        for ix in c["indexes"]:
            i = ix["name"]
            p(f" {i}_mult = {ix['mult']}")
            p(f" {i}_distinct = {ix['distinct']}")
            p(f" {i}_rep = {i}_mult * {n}_count / {i}_distinct")
            p(f" {i}_freq = {ix['freq']}")
            if ix["primary"]:
                p(f" {i}_leaf = {n}_count / primary_idx")
                P.append((i, n))
            else:
                p(f" {i}_leaf = {i}_mult * {n}_count / secondary_idx")
                S.append((i, n))
            p(f" {i}_internal = {i}_leaf * iinternal / (ifillint * iBint - imeta)")
    p(" T = m.Var(value = 5000)")
    for n in C:
        p(f" {n}_sat = m.Var(value = 1000)")
        p(f" {n}_prob = m.Var(value = 1)")
    for i, _ in P + S:
        for v, init in [("sat", 1000), ("req", 1), ("SF", 1), ("exp", 1), ("prob", 1)]:
            p(f" {i}_{v} = m.Var(value = {init})")
    eq = []
    mem = [f"1.1 * ({n}_sat + {n}_internal * dBint)" for n in C]
    mem += [f"1.1 * ({i}_sat + {i}_internal * iBint)" for i, _ in P + S]
    eq.append(" + ".join(mem) + " == M")
    eq += [f"{n}_sat == {n}_leaf * dB * {n}_prob" for n in C]
    eq += [f"{i}_sat == {i}_leaf * iB * {i}_prob" for i, _ in P + S]
    for n in C:
        idx = [f"{i}_SF" for i, c in P if c == n] + [
            f"( 1 - (1 - {i}_SF) ** {i}_mult)" for i, c in S if c == n
        ]
        terms = []
        for k in range(1, len(idx) + 1):
            for combo in itertools.combinations(idx, k):
                terms.append(("+" if k % 2 else "-") + "(" + "*".join(combo) + ")")
        eq.append(f"{n}_prob == 1 - (1 - ((" + "".join(terms).lstrip("+") + f")/1 )) ** {n}_docs")
    eq += [f"{i}_prob == 1 - ( 1 - {i}_SF) ** primary_idx" for i, _ in P]
    eq += [f"{i}_prob == 1 - ( 1 - {i}_SF) ** (secondary_idx /{i}_rep)" for i, _ in S]
    eq += [f"{i}_SF == {i}_exp / {c}_count" for i, c in P + S]
    eq += [f"{i}_req == T * {i}_freq" for i, _ in P + S]
    eq += [f"{i}_exp == {c}_count * ( 1 - (({c}_count- 1) /{c}_count) ** {i}_req)" for i, c in P]
    eq += [
        f"{i}_exp == {i}_distinct * ( 1 - (({i}_distinct- 1) /{i}_distinct) ** {i}_req)"
        for i, _ in S
    ]
    p(" m.Equations([" + ",\n ".join(eq) + "])")
    p(" m.options.SOLVER = 1\n m.solve(disp=False,debug=False)")
    p(" j = GEKKO(remote=False)\n Q1=T.value[0]")
    allnames = [(n, "dB") for n in C] + [(i, "iB") for i, _ in P + S]
    for n, B in allnames:
        p(f" {n}_evict = j.Var(value = {n}_sat.value[0] / {B})")
        p(f" {n}_E = j.Var(value = {n}_sat.value[0] / {B})")
        p(f" {n}_shots = j.Var(value=1000)")
    eq = []
    mem = [f"1.1 * ({n}_evict*dB + {n}_internal * dBint)" for n in C]
    mem += [f"1.1 * ({i}_evict*iB + {i}_internal * iBint)" for i, _ in P + S]
    eq.append(" + ".join(mem) + " == M")
    eq += [f"{n}_shots == {n}_freq * Q1 * {n}_evict / {n}_leaf" for n, _ in allnames]
    eq += [
        f"{n}_E == {n}_evict * {B} * (1 - 1 / ({n}_evict * {B})) ** {n}_shots" for n, B in allnames
    ]
    Es = "+".join(f"{n}_E" for n, _ in allnames)
    Ps = "+".join(f"{n}_freq * (1- {n}_evict / {n}_leaf)" for n, _ in allnames)
    eq += [f"{n}_E / ({Es}) == {n}_freq * (1- {n}_evict / {n}_leaf) / ({Ps})" for n, _ in allnames]
    p(" j.Equations([" + ",\n ".join(eq) + "])")
    p(" j.options.SOLVER = 1\n j.solve(disp=False)")
    p(
        " return {"
        + ", ".join(f"'{n}': 1 - {n}_evict.value[0] / {n}_leaf" for n, _ in allnames)
        + "}"
    )
    return "\n".join(L)


def random_case(rng):
    cols = []
    for c in range(rng.randint(1, 4)):
        count = float(rng.choice([1e3, 5e4, 5e5, 2.5e6, 7.5e6]))
        name = f"collection_{c + 1}"
        idx = []
        k = 1
        if rng.random() < 0.8:
            idx.append(
                {
                    "name": f"{name}_index_{k}",
                    "primary": True,
                    "mult": 1.0,
                    "distinct": count,
                    "freq": None,
                }
            )
            k += 1
        for _ in range(rng.randint(0 if idx else 1, 2)):
            mult = float(rng.choice([1, 2, 3, 10, 15]))
            idx.append(
                {
                    "name": f"{name}_index_{k}",
                    "primary": False,
                    "mult": mult,
                    "distinct": mult * count,
                    "freq": None,
                }
            )
            k += 1
        cols.append(
            {
                "name": name,
                "doc_size": float(rng.choice([40, 127, 540, 1365, 4000])),
                "count": count,
                "freq": None,
                "indexes": idx,
            }
        )
    slots = [c for c in cols] + [i for c in cols for i in c["indexes"]]
    w = [rng.random() + 0.05 for _ in slots]
    for s, x in zip(slots, w, strict=True):
        s["freq"] = x / sum(w)
    return cols


if __name__ == "__main__":
    n, seed = int(sys.argv[1]), int(sys.argv[2])
    rng = random.Random(seed)
    out = []
    while len(out) < n:
        cols = random_case(rng)
        memory = rng.choice([5e7, 2.1346688e8, 1e9])
        ns = {}
        try:
            exec(generate(cols, memory), ns)
            expected = ns["solve_me"]()
        except Exception as e:  # GEKKO failed to converge: skip the case
            print(f"skip: {e}", file=sys.stderr)
            continue
        out.append({"memory": memory, "collections": cols, "expected": expected})
    json.dump(out, sys.stdout, indent=1)
