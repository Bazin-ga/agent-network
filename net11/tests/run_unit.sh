#!/bin/bash
# run_unit.sh — every module's unit tests (in-process; a mock task interface; no threads, no services); one line per test file.
cd "$(dirname "$0")"; PY=${PY:-/data/agent-net/venv-sci/bin/python}; fail=0
for t in test_*.py; do
  out=$($PY -W ignore::ResourceWarning -m unittest -q "${t%.py}" 2>&1); rc=$?
  n=$(echo "$out" | grep -oE '^Ran [0-9]+' | grep -oE '[0-9]+'); echo "$t: ran ${n:-?} $([ $rc = 0 ] && echo OK || echo FAILED)"
  [ $rc = 0 ] || { fail=1; echo "$out" | tail -25; }
done
exit $fail
