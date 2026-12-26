"""Shotgun hill climbing (paper Algorithm 1).

Each restart generates a random valid design and repeatedly moves to its best neighbour until no
neighbour has a lower loss. The search stops after ``patience`` restarts in a row fail to improve
the best design found so far.

Restart ``i`` uses ``random.Random(seed + i)``, and restarts are consumed in index order, so the
result for a given seed is the same with or without worker processes.
"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from docdesign.cost.objectives import Bounds, Evaluation, Settings, bounds, evaluate
from docdesign.generate.random import random_design
from docdesign.model.design import Design
from docdesign.model.er import ERGraph
from docdesign.model.workload import Workload
from docdesign.transform.ops import DEFAULT_OPS, neighbours

EPS = 1e-12


@dataclass(frozen=True)
class SearchConfig:
    settings: Settings = Settings()
    patience: int = 15  # N: non-improving restarts before stopping
    seed: int = 0
    max_restarts: int = 1000
    max_steps: int = 200  # per climb, safety net
    p_skip: float = 0.25
    ops: tuple[str, ...] = DEFAULT_OPS
    workers: int = 1


@dataclass
class ClimbResult:
    restart: int
    start_loss: float
    loss: float
    steps: int
    moves: list[str]
    design: Design
    evaluation: Evaluation
    evaluations: int


@dataclass
class SearchResult:
    design: Design
    evaluation: Evaluation
    climbs: list[ClimbResult] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def history(self) -> list[tuple[int, float, float]]:
        """(restart, loss of that climb, best loss so far)."""
        out, best = [], float("inf")
        for c in self.climbs:
            best = min(best, c.loss)
            out.append((c.restart, c.loss, best))
        return out

    @property
    def evaluations(self) -> int:
        return sum(c.evaluations for c in self.climbs)


class Evaluator:
    """Memoised loss evaluation for one problem instance."""

    def __init__(
        self, er: ERGraph, workload: Workload, settings: Settings, bnds: Bounds | None = None
    ) -> None:
        self.er, self.workload, self.settings = er, workload, settings
        self.bounds = bnds or bounds(er, workload, settings.legacy)
        self.cache: dict[Design, Evaluation] = {}
        self.calls = 0

    def __call__(self, d: Design) -> Evaluation:
        ev = self.cache.get(d)
        if ev is None:
            self.calls += 1
            ev = evaluate(self.er, self.workload, d, self.settings, self.bounds)
            self.cache[d] = ev
        return ev


def climb(
    er: ERGraph, ev: Evaluator, start: Design, cfg: SearchConfig, restart: int = 0
) -> ClimbResult:
    calls0 = ev.calls
    cur, cur_ev = start, ev(start)
    start_loss = cur_ev.loss
    moves: list[str] = []
    for _ in range(cfg.max_steps):
        best_move, best_ev = None, cur_ev
        for move in neighbours(er, cur, cfg.ops):
            e = ev(move.design)
            if e.loss < best_ev.loss - EPS:
                best_move, best_ev = move, e
        if best_move is None:
            break
        cur, cur_ev = best_move.design, best_ev
        moves.append(str(best_move))
    return ClimbResult(
        restart, start_loss, cur_ev.loss, len(moves), moves, cur, cur_ev, ev.calls - calls0
    )


def _one_restart(er: ERGraph, ev: Evaluator, cfg: SearchConfig, i: int) -> ClimbResult:
    start = random_design(er, random.Random(cfg.seed + i), cfg.p_skip)
    return climb(er, ev, start, cfg, restart=i)


# worker-process state (set once per process by the pool initializer)
_W: tuple[ERGraph, Evaluator, SearchConfig] | None = None


def _init_worker(er: ERGraph, workload: Workload, cfg: SearchConfig, bnds: Bounds) -> None:
    global _W
    _W = (er, Evaluator(er, workload, cfg.settings, bnds), cfg)


def _worker_restart(i: int) -> ClimbResult:
    assert _W is not None
    er, ev, cfg = _W
    return _one_restart(er, ev, cfg, i)


def shotgun(
    er: ERGraph,
    workload: Workload,
    cfg: SearchConfig = SearchConfig(),
    on_climb: Callable[[ClimbResult, ClimbResult], None] | None = None,
) -> SearchResult:
    """Run shotgun hill climbing. ``on_climb(climb, best_so_far)`` is called after each restart."""
    t0 = time.perf_counter()
    ev = Evaluator(er, workload, cfg.settings)
    climbs: list[ClimbResult] = []
    best: ClimbResult | None = None
    remaining = cfg.patience

    def consume(c: ClimbResult) -> bool:
        nonlocal best, remaining
        climbs.append(c)
        if best is None or c.loss < best.loss - EPS:
            best, remaining = c, cfg.patience
        else:
            remaining -= 1
        if on_climb:
            on_climb(c, best)
        return remaining <= 0 or len(climbs) >= cfg.max_restarts

    workers = cfg.workers if cfg.workers > 0 else (os.cpu_count() or 1)
    if workers == 1:
        i = 0
        while not consume(_one_restart(er, ev, cfg, i)):
            i += 1
    else:
        with ProcessPoolExecutor(
            workers, initializer=_init_worker, initargs=(er, workload, cfg, ev.bounds)
        ) as pool:
            i, done = 0, False
            while not done:
                batch = list(pool.map(_worker_restart, range(i, i + workers)))
                i += workers
                for c in batch:
                    if consume(c):
                        done = True
                        break
    assert best is not None
    return SearchResult(best.design, best.evaluation, climbs, time.perf_counter() - t0)
