"""equiv_scenario.py ROOT [key=value ...] — scripted, deterministic sessions (fake clock, mock task interface, no threads) on the net11
package found in ROOT/net11 (configuration net11 + the given --set overrides). Session A (5 tasks, 8 agents, every mechanism on): gate calls
(opening, holds, waking), dealt starting points, views, takes / releases / queue, accepted and not accepted deliveries, stalls, reader
claims, asks, a writer's split, sleeps, lease expiry, 'staff' events. Session B (2 tasks, 6 agents, readers off): DORMANCY SUGGESTED, queue
and handover, sleeps and wakes. Prints every reply, then every event (volatile field 'ms' removed; the run home printed as <HOME>).
test_useful.py runs it on the net11 installed before useful='tight' and on the current one: the outputs must be identical byte for byte."""
import json, os, random, sys
ROOT = os.path.realpath(sys.argv[1])
def val(v):
    try: return json.loads(v)
    except ValueError: return v
SETS = {k: val(v) for k, v in (a.split('=', 1) for a in sys.argv[2:] if '=' in a)}
sys.path.insert(0, os.path.join(ROOT, 'net11', 'tests'))
import harness   # inserts ROOT itself (its grandparent) into sys.path, so `net11` is ROOT/net11
from net11 import core, staffing, gateway as gwy, leases
assert os.path.realpath(core.__file__).startswith(ROOT), core.__file__
n = [0]


def session(name, sets, tasks, count, script):
    h = harness.Harness(dict(sets, **SETS), tasks=tasks, count=count); AG = [f'a{i}' for i in range(count)]; rng = random.Random(f'20261118|{name}')
    def out(kind, ag, what, r):
        n[0] += 1; print(json.dumps([n[0], name, round(core.now() - 1_800_000_000.0, 2), kind, ag, what, r], default=str).replace(h.home, '<HOME>'))
    def net(ag, cmd, **a):
        try: r = h.net(ag, cmd, **a)
        except Exception as e: r = f'EXC {type(e).__name__}: {e}'
        out('net', ag, [cmd, a], r); return r or ''
    def tool(ag, d):
        try: r = h.tool(ag, d)
        except Exception as e: r = f'EXC {type(e).__name__}: {e}'
        out('tool', ag, d, r); return r
    def gate(ag): out('gate', ag, None, h.gate(ag))
    def mine(ag):
        with core.LOCK: return leases.sub_of(ag, gwy.subgoals(), core.now())
    def free():
        with core.LOCK: return [g['item'] if 'item' in g else g['game'] for g in gwy.subgoals() if not leases.writer(g, core.now())]   # neutral names (2026-11-19) or the old ones
    def bg():   # the background loops at this moment: the stint tracker, then the lease loop (expiries, handovers, readers, splits, staff)
        with core.LOCK: staffing.track(gwy.subgoals(), core.now())
        leases.loop()
    try: script(h, AG, rng, net, tool, gate, mine, free, bg)
    finally:
        for e in h.events():
            e.pop('ms', None); out('event', e.get('agent'), e['ev'], e)
        h.close()


def script_a(h, AG, rng, net, tool, gate, mine, free, bg):
    for a in AG: gate(a)                                   # opening: released up to max(3, useful), dealt items taken as leases
    for a in AG: net(a, 'view')
    for i, a in enumerate(AG[:4]):
        k = mine(a)
        if k: tool(a, {'cmd': 'submit', 'game': k, 'code': f'# SPEED={1.0 if i % 2 else 2.5}'})
    h.tick(30); bg()
    k2 = mine('a2')
    if k2: net('a2', 'release', sub=k2, note='tried blocking; no gain')
    net('a3', 'sleep', note='done for now')
    for a in AG: gate(a)
    for a in AG: net(a, 'view')
    k0, k1 = mine('a0'), mine('a1')
    for a in AG[4:]:
        if not mine(a) and free(): net(a, 'take', sub=free()[0])
    if k1: net('a5', 'queue', item=k1); net('a6', 'probe', sub=k1)
    if k0:
        net('a7', 'probe', sub=k0); net('a0', 'ask', task='a faster kernel for the inner loop', done='kernel + timing', sub=k0)
        net('a0', 'split', item=k0, plan='keep 0.4 | the core\n0.3 | the tokenizer | tok()\n0.3 | the tests')
    for a in AG: net(a, 'view')
    for step in range(14):                                 # 14 x 3 min: deliveries, releases, takes, sleeps, wakes, expiries, stalls
        h.tick(180); bg()
        for a in AG:
            gate(a)
            if not core.is_online(a): continue
            x = rng.random(); k = mine(a)
            if k and x < 0.45: tool(a, {'cmd': 'submit', 'game': k, 'code': f'# SPEED={round(1 + 3 * rng.random(), 2)}'})
            elif k and x < 0.65: net(a, 'release', sub=k, note=f'step {step}')
            elif not k and x < 0.4 and free(): net(a, 'take', sub=rng.choice(free()))
            elif not k and x < 0.5: net(a, 'sleep', note=f'step {step}')
            elif x < 0.6: net(a, 'take', id=rng.randint(1, 3))
            if rng.random() < 0.5: net(a, 'view')
        if step == 6: h.tick(1300); bg()                   # leases expire, reader claims expire
    for a in AG: net(a, 'view')


def script_b(h, AG, rng, net, tool, gate, mine, free, bg):
    for a in AG: gate(a)                                   # opening: max(3, 2 free items) released; the rest held
    for a in AG: net(a, 'view')                            # the agent without a lease: DORMANCY SUGGESTED
    w0 = mine('a0'); net('a2', 'queue', item=w0) if w0 else None
    if w0: tool('a0', {'cmd': 'submit', 'game': w0, 'code': '# SPEED=3'}); net('a0', 'release', sub=w0, note='blocked loop helps')
    h.tick(6); bg(); net('a2', 'view')                     # HANDOVER from the queue
    net('a0', 'view'); net('a0', 'sleep', note='nothing left for me')
    for step in range(10):
        h.tick(240); bg()
        for a in AG:
            gate(a)
            if not core.is_online(a): continue
            k = mine(a); x = rng.random()
            v = net(a, 'view')
            if 'DORMANCY SUGGESTED' in v and x < 0.7: net(a, 'sleep', note=f'step {step}')
            elif k and x < 0.5: tool(a, {'cmd': 'submit', 'game': k, 'code': f'# SPEED={round(1 + 4 * rng.random(), 2)}'})
            elif k and x < 0.75: net(a, 'release', sub=k, note=f'step {step}')
            elif not k and free() and x < 0.6: net(a, 'take', sub=free()[0])


session('A', {'split_idle_s': 60}, ('t1', 't2', 't3', 't4', 't5'), 8, script_a)
session('B', {'readers': False}, ('t1', 't2'), 6, script_b)
