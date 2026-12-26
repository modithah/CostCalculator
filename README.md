# DocDesign 2.0: design optimizer for document stores

Given an entity–relationship schema and a query workload, DocDesign searches for a document-store
(e.g. MongoDB) schema that balances four goals with weights you choose:

- query cost
- storage size
- document depth
- heterogeneity of collections

It is the prototype behind *Hewasinghage, Nadal, Abelló, Zimányi: "Automated database design for
document stores with multicriteria optimization", Knowledge and Information Systems 65 (2023)*.

![overview](overview.png)

The optimizer is written in Java (HyperGraphDB for the designs, AIMA for hill climbing). A small
Python service (`data/python/API.py`) solves the buffer-cache model that turns access
frequencies into miss rates.

## Requirements

- Java 17 or newer, and Maven 3.8 or newer
- Python 3.9 or newer for the solver service. `run.sh` creates the solver's environment in
  `CostCalculator/data/python/.venv`, using [uv](https://docs.astral.sh/uv/) if it is installed.

## Quick start

```bash
cd CostCalculator
./run.sh server     # solver service + web server on http://localhost:4567
./run.sh optimize   # solver service + one optimisation of the configured schema
./run.sh test       # solver service + the test suite
./run.sh solver     # only the solver service (http://127.0.0.1:5000)
```

`run.sh` starts the solver service if it isn't already running and stops it when it exits. Extra
arguments go to Maven:

```bash
./run.sh optimize -Ddocdesign.patience=10 -Ddocdesign.weights=0.7,0.2,0.05,0.05
```

### Without run.sh

```bash
cd CostCalculator
python3 -m venv data/python/.venv
data/python/.venv/bin/pip install -r data/python/requirements.txt
data/python/.venv/bin/python data/python/API.py &     # solver service

mvn compile exec:java                                  # optimizer
mvn compile exec:java -Dexec.mainClass=edu.upc.essi.server.WebServer   # web server
mvn test
```

HyperGraphDB 1.3 needs `--add-opens java.base/java.lang.ref=ALL-UNNAMED` (plus `java.lang` and
`java.util`) on Java 9 and newer.

- **Through Maven:** `.mvn/jvm.config` (for `exec:java`) and the surefire configuration (for tests)
  already pass these flags.
- **Through plain `java`:** add the flags yourself.

## Configuration

Every setting is a system property (`-Ddocdesign.<name>=...`) or an environment variable
(`DOCDESIGN_<NAME>`). The defaults work from `CostCalculator/`.

| setting | default | meaning |
|---|---|---|
| `schema` | `data/schemas/rubis/rubis.json` | ER schema to optimise |
| `workload` | `data/schemas/rubis/workload.json` | query workload (must use the schema's atom names) |
| `weights` | `0.8,0.1,0.05,0.05` | weights of query cost, storage, depth, heterogeneity |
| `patience` | `30` | stop after this many restarts in a row without improvement |
| `hgdir` | `<tmp>/docdesign-hg` | where the temporary design databases are created |
| `solver` | `http://127.0.0.1:5000/api/v1/resources/books/all` | solver service URL |
| `solver_script` | `data/python/solve.py` | generated solver model (`API.py` reads `DOCDESIGN_SOLVER_SCRIPT` too) |
| `uploads` | `<hgdir>/upload` | upload directory of the web server |

The solver service listens on `127.0.0.1:${DOCDESIGN_SOLVER_PORT:-5000}`.

### Input formats

ER schema. The key starting with `*` is the entity identifier; the other keys are attributes
and their sizes in bytes.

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

## Web server

`edu.upc.essi.server.WebServer` (Spark, port 4567):

| endpoint | what |
|---|---|
| `GET /hello` | health check |
| `POST /uploadUsecase` | upload an ER schema (multipart field `uploaded_file`) |
| `POST /uploadWorkload` | upload a workload (multipart field `uploaded_file`) |
| `POST /weights/` | set the weights, e.g. `{"Query": 0.7, "Size": 0.2, "Depth": 0.05, "Heterogeneity": 0.05}` |
| `GET /run/:iters` | optimise with `:iters` restarts of patience; returns the design and its metrics |

Without uploads, the web server uses the configured schema and workload.

## How it works

1. **Random start.** `GenerateRandomDesign` builds a random valid design: each relationship is
   referenced or nested on either side.
2. **Hill climbing.** `WorkflowExecutions` improves it with the `union`, `flatten`, `group`,
   `embed` and `segregate` transformations (`ops/Transformations`) until no neighbour has a
   lower loss.
3. **Restarts.** `ShotgunHillClimbing` restarts until `patience` restarts in a row bring no
   improvement.
4. **Loss.** Each design is scored by the normalised weighted sum of the four objectives
   (`optimizer/costfunctions`). For query cost:
   - `CostOperations` computes sizes and per-atom counts;
   - `QueryCalculator` computes how often each collection and index is accessed;
   - `SolverWriter` and `API.py` solve the cache model for the miss rates.

## Tests

`mvn test` (or `./run.sh test`) builds the paper's Table 7 and Listing 1 designs and checks:

- their storage against hand-computed values;
- relationship multiplicities;
- the query-cost bound;
- when the solver service is running, the query costs.

The expected values match the Python rewrite (branch `python-rewrite`), which implements the same
cost model.

## Bugs fixed in this version

**Build and runtime**
- The build failed on current Maven: the HyperGraphDB repository was declared over `http`.
- Hard-coded Windows paths are now configurable settings; the default schema and workload are
  now a matching pair.
- The shared HyperGraphDB is opened lazily instead of whenever `Const` loads.
- `API.py` used `imp`, which was removed in Python 3.12. It now finds `solve.py` itself, binds to
  localhost, and reports solver failures instead of crashing.
- A failing restart made shotgun hill climbing loop forever.
- The web server's own copy of the search state was never initialised, so every `/run` failed
  with a NullPointerException.
- `/hello` overwrote the uploaded workload path with `"dsda"`.
- The `exec:java` main class could not be overridden.

**Search**
- **Duplicate detection never matched.** It hashed the design including its database path. It
  now uses a canonical form with no paths or random names, and children sorted.
- **Transformations were applied twice.** Each candidate was transformed on two copies, and
  failed transformations were still offered as moves.
- **Union and Flatten are used again.** Their candidate generation was commented out.
- **Copies are cleaned up.** Every candidate's database stayed open forever, in directories
  nested inside each other. They are now siblings, and the unused ones are closed and deleted.
- **Each design is evaluated once.** The GEKKO solver used to run about 4 times per design.
- `segregate` reported failure on success; `Hyperedge.equals` never compared parents (missing
  braces); `DesignGoal.evaluate` threw a NullPointerException; and `SizeComparator` overflowed
  for collections more than 2 GB apart.

**Cost model**
- **Relationship multiplicities follow the declared direction.** They were looked up by
  alphabetical order, which reversed most RUBiS relationships (1 bid per user instead of 15).
- **Documents read per query = instances / distinct values.** The old formula counted every
  reference in a document as a document read: 125,000 reads to find one user via a region.
- **The query-cost upper bound is usable.** It is now the all-miss cost of the normalised design;
  the old bound was about 10^5 times any real cost, so the query weight had no effect.
- **Unanswerable queries cost their worst case.** They used to cost nothing, and they made the
  per-query costs shift onto the wrong queries.
- **Key names of embedded documents** were counted `count²` times.
- **Atoms inside nested documents** were counted once instead of along their relationship path.
- **Repeated atoms** in a collection overwrote each other instead of adding up.
- **The relationship tree used for multipliers** attached relationships several times, multiplied
  every matching path, and looped forever on unconnected relationships.
- **Solver input for collections with several document types** was broken.
- **Index matching in the solver** confused `collection_1` with `collection_10`.
- **When everything fits in memory**, GEKKO returned negative miss rates; that case now gets 0.
  When GEKKO otherwise returns impossible miss rates, `API.py` falls back to a SciPy solver
  (`data/python/cache_model.py`) verified against GEKKO.

These fixes change the optimizer's results, so they no longer reproduce the paper's numbers.

**Removed:** unused scratch classes and dead code (old cost generators, query generators, the
Jena mapper, estocada samples), the Jena/Xerces/IRI dependencies, IDE files, the committed jar,
a stray database directory, `.pyc` files and the generated `solve.py`.

**Known limitation:** the paper's Split and Nest transformations are not implemented in Java, so
hill climbing often stops in poor local optima. The Python rewrite has them, plus a `drop` move.
