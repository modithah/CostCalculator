#!/usr/bin/env bash
# DocDesign (Java prototype) launcher.
#
#   ./run.sh server     solver service + web server (http://localhost:4567)
#   ./run.sh optimize   solver service + shotgun hill climbing on the configured schema
#   ./run.sh solver     only the Python solver service (http://127.0.0.1:5000)
#   ./run.sh test       solver service + mvn test
#
# Extra arguments are passed to Maven, e.g.
#   ./run.sh optimize -Ddocdesign.patience=10 -Ddocdesign.weights=0.7,0.2,0.05,0.05
#
# Needs Java 17+ and Maven; Python 3.9+ (uv is used if installed). The solver's virtual
# environment is created in data/python/.venv on first use.
set -euo pipefail
cd "$(dirname "$0")"

PY_DIR=data/python
VENV=$PY_DIR/.venv
SOLVER_PORT=${DOCDESIGN_SOLVER_PORT:-5000}

setup_python() {
  if [ ! -x "$VENV/bin/python" ]; then
    echo "Creating solver environment in $VENV"
    if command -v uv >/dev/null 2>&1; then
      uv venv -q "$VENV"
      uv pip install -q --python "$VENV/bin/python" -r "$PY_DIR/requirements.txt"
    else
      python3 -m venv "$VENV"
      "$VENV/bin/pip" install -q -r "$PY_DIR/requirements.txt"
    fi
  fi
}

solver_up() {
  curl -s -m 2 "http://127.0.0.1:$SOLVER_PORT/" >/dev/null 2>&1
}

start_solver() {
  setup_python
  if solver_up; then
    echo "Solver service already running on port $SOLVER_PORT"
    return
  fi
  echo "Starting solver service on port $SOLVER_PORT (log: $PY_DIR/solver.log)"
  DOCDESIGN_SOLVER_PORT=$SOLVER_PORT "$VENV/bin/python" "$PY_DIR/API.py" >"$PY_DIR/solver.log" 2>&1 &
  SOLVER_PID=$!
  trap 'kill $SOLVER_PID 2>/dev/null || true' EXIT
  for _ in $(seq 1 30); do
    solver_up && return
    sleep 1
  done
  echo "Solver service did not start; see $PY_DIR/solver.log" >&2
  exit 1
}

cmd=${1:-}
shift || true
case "$cmd" in
  server)
    start_solver
    echo "Web server on http://localhost:4567 (Ctrl+C to stop)"
    mvn -q -B compile exec:java -Dexec.mainClass=edu.upc.essi.server.WebServer "$@"
    ;;
  optimize)
    start_solver
    mvn -q -B compile exec:java "$@"
    ;;
  solver)
    setup_python
    exec "$VENV/bin/python" "$PY_DIR/API.py"
    ;;
  test)
    start_solver
    mvn -B test "$@"
    ;;
  *)
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
