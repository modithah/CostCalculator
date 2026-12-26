# DocDesign: automated database design for document stores

Given an entity–relationship (ER) schema and a query workload, DocDesign searches for a document-store
(e.g. MongoDB) schema that balances four objectives. You choose how much each one matters:

| objective | meaning |
|---|---|
| query cost | estimated cache misses of the workload, from a B-tree/LRU buffer-cache model |
| storage | total bytes of all collections |
| depth | average nesting depth of documents |
| heterogeneity | how many document types share a collection or list, weighted by nesting level |

This is a Python rewrite of the prototype behind *Hewasinghage, Nadal, Abelló, Zimányi: "Automated
database design for document stores with multicriteria optimization", Knowledge and Information
Systems 65 (2023)*, also known as DocDesign 2.0. The original Java/HyperGraphDB code is kept in
[`legacy/`](legacy/) for reference. The two implementations differ: see [Differences from the Java
prototype](#differences-from-the-java-prototype).

![overview](overview.png)

## Install

Requires Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                 # core + dev tools
uv sync --extra ui      # also the Streamlit UI
```

## Usage

```bash
# search for a design (weights: query,storage,depth,heterogeneity)
uv run docdesign optimize data/rubis.json data/workload.json \
    --weights 0.7,0.2,0.05,0.05 --patience 15 --seed 1 --workers 0 --out best.json

# evaluate a given design
uv run docdesign evaluate data/rubis.json data/workload.json --design tests/fixtures/table7.json

# a random valid design, and a random workload for a synthetic schema
uv run docdesign random data/rubis.json --seed 3 --readable
uv run docdesign random-workload data/synthetic/30.json > wl30.json

# web UI (bind to localhost; Streamlit otherwise listens on all interfaces)
uv run --extra ui streamlit run src/docdesign/ui/app.py --server.address 127.0.0.1
```

`optimize` prints JSON containing:

- the loss and the four objective values;
- per-collection sizes and per-query costs;
- the moves of the best climb;
- the design in readable form, in the same style as the paper's listings.

`--out` writes the exact design so that `evaluate` can load it again. `--legacy` reproduces the
Java cost model, including its bugs, for comparison.

### Inputs

These are the same JSON formats the prototype used. ER schema: the key starting with `*` is the
entity identifier; the other keys are attributes and their sizes in bytes.

```json
{"atoms": [{"USER": {"*U_ID": {"count": 500000, "size": 4}, "U_F_NAME": 20}},
           {"BID":  {"*B_ID": {"count": 7500000, "size": 4}, "B_PRICE": 4}}],
 "relationships": [{"U_ID": {"B_ID": "1~15"}}]}
```

`"A": {"B": "x~y"}` means each `B` relates to `x` instances of `A`, and each `A` relates to `y`
instances of `B`. In the example, a bid has 1 user and a user has 15 bids.

Workload: a selection attribute, projections and a relative frequency per query.

```json
{"queries": [{"name": "User bids", "frequency": 0.2, "selectName": "U_ID",
              "projections": ["B_ID", "B_PRICE"]}]}
```

## How it works

| module | what |
|---|---|
| `model/er.py`, `model/workload.py` | the immutable ER graph and the queries |
| `model/design.py` | designs as frozen hypergraph trees: a collection holds documents; a document holds atoms, relationships, embedded documents and lists. Includes the validity checks (paper Def. 1–3) |
| `generate/random.py` | random valid initial designs (paper Algorithms 2–4) |
| `transform/ops.py` | moves: `union`, `segregate`, `embed`, `split`, `nest`, `group`, `flatten` (paper Sect. 5.2), the shortcuts `embed_collection` and `split_out`, and `drop` (see below) |
| `cost/size.py` | collection sizes and per-atom instance counts |
| `cost/access.py` | how often each collection and index is accessed by the workload |
| `cost/cache.py` | the buffer-cache model, solved with SciPy (brentq plus least squares with an analytic Jacobian) |
| `cost/objectives.py` | the four objectives and the normalised weighted loss |
| `search/shotgun.py` | shotgun hill climbing (paper Algorithm 1) with memoisation, a seed and optional worker processes |

Every move produces a new immutable design and is kept only if the result is valid. Designs
compare structurally, so a design that has already been evaluated is never evaluated again. A
seed gives the same result with or without workers, and for any `PYTHONHASHSEED`.

## Differences from the Java prototype

Each item below can be tested; the legacy behaviour is still available with `--legacy` where
noted.

**Cost model fixes**
- **Relationship multiplicities follow the declared direction.** The Java code looked them up by
  the alphabetical order of the two IDs, which reversed most RUBiS relationships (e.g. 1 bid per
  user instead of 15). `--legacy` restores it.
- **Document reads use `instances / distinct values`.** The Java code divided by the
  collection's document count, so selecting by an ID stored as a reference counted every
  reference as a document read: 125,000 reads per query when it hit the REGION collection.
  `--legacy` restores it.
- **Queries are routed per document type.** In a mixed collection, a query can no longer combine
  fields of two unrelated document types, and the 32 KB document-size limit is checked per
  document type rather than averaged over the collection.
- **Unanswerable queries cost their worst case.** In the Java code, a query the design couldn't
  answer simply cost nothing.
- **The query-cost upper bound** used for normalisation is the all-miss cost of the normalised
  design. The Java bound summed every instance reachable in the ER graph, about 10^5 times any
  real cost, so the query weight had essentially no effect. `--legacy` restores it.
- **Embedded-document key names** are counted once per instance and use entity labels, not
  UUID-based names.
- **Atoms inside nested documents** are multiplied along their relationship path; Java used 1.
- **Workloads that fit in memory** get a miss rate of 0. GEKKO returned negative miss rates there.
- **Depth and heterogeneity** follow the paper's definitions (average depth, level-weighted
  heterogeneity). Java used maxima. `--legacy` restores them.

**Search fixes**
- **Duplicate detection works.** The Java code hashed designs including their database
  path, so no two candidates ever matched.
- **All seven transformations are used.** The Java code had Union and Flatten disabled and
  implemented neither Split nor Nest.
- **The random generator uses the paper's skip probability, 0.25.** The Java code used 0.
- **Stricter validity:** every relationship must be stored somewhere with both ends present, and
  a collection or list cannot hold two documents with the same root.

**Moves not in the paper**
- `embed_collection` (union followed by embed, optionally keeping a copy) and `split_out` (split
  followed by segregate). Hill climbing evaluates one step at a time, and the heterogeneous
  intermediate design is nearly always worse than either end.
- `drop`, which removes a document, list or reference that is also stored elsewhere. Without it,
  redundancy from the random start can never be removed.

**Engineering**
- Everything runs in memory: no HyperGraphDB database per candidate, no generated
  `solve.py`, no Flask service.
- One evaluation takes a few milliseconds, against hundreds of milliseconds per GEKKO solve
  before.

Because of these fixes, the numbers differ from the paper's. For example, the paper's Table 7
design is not what this cost model ranks best for RUBiS.

## Verification

```bash
uv run pytest            # unit, golden, property-based (hypothesis), CLI and UI tests
uv run ruff check src tests && uv run pyright
```

- `tests/test_solver_golden.py` compares the SciPy cache model with GEKKO:
  - on the prototype's own generated `legacy/data/python/solve.py`;
  - on 12 random inputs from `tests/golden/gekko_codegen.py`, a port of the Java `SolverWriter`.

  The two agree to within 1e-6, and in practice to within about 1e-11.
- `tests/test_transform.py`:
  - reproduces the paper's Fig. 5 chain of transformations;
  - checks with hypothesis that random designs and every move stay valid;
  - checks that `group`/`flatten`, `nest`/`flatten` and `union`/`segregate` undo each other.
- `tests/test_cost.py` checks storage figures computed by hand for the paper's Table 7 and Listing 1
  designs.

## Data

- `data/rubis.json` and `data/workload.json`: the RUBiS example and workload from the paper.
- `data/booksample1.json`: a small two-entity example, with its workload in
  `data/workload-booksample1.json`.
- `data/synthetic/{3,5,10,15,20,30}.json`: synthetic schemas for scalability tests. These are
  repaired copies of the prototype's `difsizes` inputs: trailing commas fixed, and attribute
  names that were duplicated across entities renamed. `1.json` and `25.json` were dropped because
  they declare relationships between attributes.

## Legacy

`legacy/` holds the original Java prototype (Maven, HyperGraphDB, AIMA) and its Python solver
service, unchanged except for the removal of build outputs, IDE files and a stray database
directory. They remain available in the git history.
