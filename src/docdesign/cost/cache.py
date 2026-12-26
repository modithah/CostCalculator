"""Buffer-cache miss rates of collections and indexes under a workload.

This is the model the Java prototype generated as GEKKO code (``SolverWriter`` -> ``solve.py``)
and ran through a Flask service, solved directly with SciPy:

1. **Saturation**: find the number of requests ``T`` after which the blocks touched by the
   workload (data B-tree leaves plus index leaves, plus all internal blocks, with 10% overhead)
   fill the memory ``M``. Every term is an explicit function of ``T``, so this is a 1-D root.
2. **Steady state (LRU)**: find, per structure, the number of cached leaf blocks ``evict`` such
   that memory is exactly used and each structure's share of evictions matches its share of
   misses. Solved with bounded least squares from the stage-1 point.

The miss rate of a structure is ``1 - evict / leaf``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import brentq, least_squares

# Storage engine constants (WiredTiger-like defaults used by the prototype).
D_INTERNAL = 22
D_META = 6
D_B = 4096 * 8
D_FILL = 1
D_BINT = 4096
D_FILLINT = 0.75
I_INTERNAL = 22
I_META = 30
I_B = 4096 * 8
I_FILL = 1
I_BINT = 4096 * 4
I_FILLINT = 0.75
PRIMARY_IDX = math.floor((I_FILL * I_B - I_META) / 15)
SECONDARY_IDX = math.floor((I_FILL * I_B - I_META) / 8)
DEFAULT_MEMORY = 2.1346688e8  # bytes of cache, as hard-coded in the prototype
MAX_DOC_SIZE = 4096 * 8  # documents larger than a block are out of the model's scope


@dataclass
class IndexSpec:
    name: str
    primary: bool
    mult: float  # entries per document (1 for primary)
    distinct: float  # distinct keys
    freq: float


@dataclass
class CollectionSpec:
    name: str
    doc_size: float
    count: float
    freq: float
    indexes: list[IndexSpec] = field(default_factory=list)


class OutOfScope(ValueError):
    """The design cannot be evaluated by the cache model (e.g. documents bigger than a block)."""


@dataclass
class _Struct:
    name: str
    freq: float
    leaf: float
    internal: float
    block: float
    block_int: float


def _structures(cols: list[CollectionSpec]) -> list[_Struct]:
    out: list[_Struct] = []
    for c in cols:
        docs = math.floor((D_FILL * D_B - D_META) / c.doc_size)
        if docs < 1:
            raise OutOfScope(f"{c.name}: documents of {c.doc_size:.0f} bytes exceed a block")
        leaf = c.count / docs
        out.append(
            _Struct(
                c.name, c.freq, leaf, leaf * D_INTERNAL / (D_FILLINT * D_BINT - D_META), D_B, D_BINT
            )
        )
        for ix in c.indexes:
            ileaf = (c.count / PRIMARY_IDX) if ix.primary else (ix.mult * c.count / SECONDARY_IDX)
            out.append(
                _Struct(
                    ix.name,
                    ix.freq,
                    ileaf,
                    ileaf * I_INTERNAL / (I_FILLINT * I_BINT - I_META),
                    I_B,
                    I_BINT,
                )
            )
    return out


def _pow1m(x: float, k: float) -> float:
    """(1 - x) ** k, stable for tiny x and huge k."""
    if x >= 1.0:
        return 0.0
    return math.exp(k * math.log1p(-x))


def _touch_probabilities(cols: list[CollectionSpec], t: float) -> list[float]:
    """Probability that a leaf block of each structure has been touched after ``t`` requests."""
    probs: list[float] = []
    for c in cols:
        docs = math.floor((D_FILL * D_B - D_META) / c.doc_size)
        miss_all = 1.0  # probability a given document is reached by none of the indexes
        idx_probs: list[float] = []
        for ix in c.indexes:
            n = c.count if ix.primary else ix.distinct
            req = t * ix.freq
            exp = n * (1.0 - _pow1m(1.0 / n, req)) if n > 1 else min(req, n)
            sf = exp / c.count
            if ix.primary:
                p_doc = sf
                idx_probs.append(1.0 - _pow1m(sf, PRIMARY_IDX))
            else:
                p_doc = 1.0 - _pow1m(sf, ix.mult)
                rep = ix.mult * c.count / ix.distinct
                idx_probs.append(1.0 - _pow1m(sf, SECONDARY_IDX / rep))
            miss_all *= 1.0 - p_doc
        probs.append(1.0 - miss_all**docs)
        probs.extend(idx_probs)
    return probs


def miss_rates(cols: list[CollectionSpec], memory: float = DEFAULT_MEMORY) -> dict[str, float]:
    """Miss rate per collection and index name."""
    if not cols:
        return {}
    structs = _structures(cols)
    fixed = sum(1.1 * s.internal * s.block_int for s in structs)
    full = sum(1.1 * (s.leaf * s.block + s.internal * s.block_int) for s in structs)
    if full <= memory:  # everything fits in memory
        return {s.name: 0.0 for s in structs}
    if fixed >= memory:  # not even the internal B-tree levels fit
        return {s.name: 1.0 for s in structs}

    def used(log_t: float) -> float:
        probs = _touch_probabilities(cols, math.exp(log_t))
        sat = sum(1.1 * s.leaf * s.block * p for s, p in zip(structs, probs, strict=True))
        return (sat + fixed) / memory - 1.0

    lo, hi = -10.0, 5.0
    while used(hi) < 0 and hi < 200:
        hi += 5.0
    if used(hi) < 0:  # saturation never reached: the workload's working set fits
        return {s.name: 0.0 for s in structs}
    # the stubs type brentq as possibly returning a tuple (full_output=True); not here
    log_t = float(brentq(used, lo, hi, xtol=1e-12, rtol=1e-12, maxiter=500))  # pyright: ignore
    t = math.exp(log_t)
    probs = _touch_probabilities(cols, t)

    leaf = np.array([s.leaf for s in structs])
    block = np.array([s.block for s in structs])
    internal_bytes = np.array([s.internal * s.block_int for s in structs])
    freq = np.array([s.freq for s in structs])
    x0 = np.clip(np.array(probs), 1e-9, 1.0)  # cached fraction of leaves at saturation

    lb = leaf * block
    tiny = 1.0 + 1e-12

    def parts(x: np.ndarray):
        eb_raw = x * lb
        eb = np.maximum(eb_raw, tiny)
        shots = freq * t * x
        g = np.log1p(-1.0 / eb)
        w = np.exp(shots * g)
        e = eb * w
        p = freq * (1.0 - x)
        return eb_raw, eb, shots, g, w, e, p

    def residuals(x: np.ndarray) -> np.ndarray:
        _, _, _, _, _, e, p = parts(x)
        mem = (np.sum(1.1 * (x * lb + internal_bytes)) - memory) / memory
        se, sp = e.sum(), p.sum()
        share = e / se - p / sp if se > 0 and sp > 0 else np.zeros_like(e)
        return np.concatenate(([mem * 10.0], share))

    def jacobian(x: np.ndarray) -> np.ndarray:
        eb_raw, eb, shots, g, w, e, p = parts(x)
        # dE/dx = w * [(1 + shots/(eb-1)) * dEB/dx + eb * g * freq * t]
        deb = np.where(eb_raw > tiny, lb, 0.0)
        de = w * ((1.0 + shots / (eb - 1.0)) * deb + eb * g * freq * t)
        dp = -freq
        se, sp = e.sum(), p.sum()
        jac = np.empty((len(x) + 1, len(x)))
        jac[0] = 10.0 * 1.1 * lb / memory
        if se > 0 and sp > 0:
            jac[1:] = (
                np.diag(de / se)
                - np.outer(e / se**2, de)
                - np.diag(dp / sp)
                + np.outer(p / sp**2, dp)
            )
        else:
            jac[1:] = 0.0
        return jac

    x = x0
    try:
        with np.errstate(all="ignore"):
            if np.all(np.isfinite(residuals(x0))):
                sol = least_squares(
                    residuals,
                    x0,
                    jac=jacobian,  # pyright: ignore[reportArgumentType] - stubs say str
                    bounds=(0.0, 1.0),
                    xtol=1e-14,
                    ftol=1e-14,
                    gtol=1e-14,
                    max_nfev=20000,
                )
                if np.all(np.isfinite(sol.x)):
                    x = sol.x
    except (np.linalg.LinAlgError, ValueError):
        pass  # keep the saturation estimate (cached fraction = touch probability)
    return {s.name: float(1.0 - xi) for s, xi in zip(structs, x, strict=True)}
