#!/bin/bash
# svc_dry_net11.sh SCRATCH — the installed svc.sh with loop()/bridge() replaced by printers (nothing is started), a fake RUN_ROOT per (ARCH, task
# type): net11 / net11is get exactly net10w's gateway and bridge lines, and a netd line that runs net11/netd11.py with their --config.
set -u
CX=/data/agent-net/coral-exp; S=$1; rm -rf "$S"; mkdir -p "$S"
sed -e 's/^loop() {.*$/loop() { local n=$1; shift; echo "LOOP $n: $*"; }/' -e 's/^bridge() {.*$/bridge() { echo "BRIDGE $*"; }/' "$CX/svc.sh" > "$S/svc.sh"
pass=0; fail=0
run() { R="$S/runs/$1/x-$2"; mkdir -p "$R/kb/net" "$R/gw" "$R/kb/task"; echo "$1" > "$R/kb/arch.txt"; echo 4 > "$R/kb/count"
        echo 40001 > "$R/gw/port"; echo 40002 > "$R/kb/net/port"; echo 40003 > "$R/kb/net/gwproxy-port"; touch "$R/kb/task_$2.yaml"
        bash "$S/svc.sh" "$R" 2>&1 | sort | sed "s#$R#RUN#g"; }
for t in algotune arc3 scicode; do
  w=$(run net10w $t)
  for a in net11 net11is; do
    n=$(run $a $t)
    exp=$(echo "$w" | sed -E "s#^LOOP net: (.*) $CX/netd10w.py (.*) --direction max --check auto (.*)\$#LOOP net: \1 $CX/net11/netd11.py \2 --direction max --check auto --config $a \3#")
    if [ "$n" = "$exp" ]; then pass=$((pass+1)); echo "PASS $a $t"; else fail=$((fail+1)); echo "FAIL $a $t"; diff <(echo "$exp") <(echo "$n"); fi
  done
done
echo "net11 algotune:"; run net11 algotune | grep -E 'LOOP (gw|net)'
echo "=== $pass/$((pass+fail)) as expected"; [ $fail = 0 ]
