"""A fresh context for a new item (config 'ctx_new_item', net12; research/agent-net-2026-11-13/ctx-study.md, email 142). An agent whose
context is long does worse on an item it has never worked on than the same agent in a fresh session. So when a write lease starts on an
item its agent has NEVER HELD (a sub-goal dealt, taken, claimed, seen, handed over or moved to it; an ask taken, dealt or handed over), the
netd MARKS the agent: RUN/kb/ctxrot/<agent>/mark = {seq, t, item, via, tokens, gap_s, rotate}, written whole (seq counts the agent's marks).
A re-take of an item the agent held before is no mark. The agent's launcher (bin/claude with coral-exp/ctxrot.py, outside the sandbox)
reads the mark within ~15 s and measures the session's context: above `tokens` (ctx_new_item_tokens) it interrupts the session, as its
watchdog does at HARD, and the restart continues in a FRESH session that starts from a handoff note written for that item and the agent's
`net view`; at or below `tokens` the mark is cleared and nothing happens. At most one such rotation per agent per gap_s
(ctx_new_item_gap_s): a mark within the gap after the agent's last rotation is written with rotate=false (measured and logged only).
The launcher reports each decision on POST /ctx (an endpoint for the launcher, not a `net` command):
  op 'measure'  the context at the mark and the decision (rotate | below | gap | fresh: no session to rotate); a rotation starts the gap
  op 'fresh'    the fresh session starts: the netd renews the agent's lease on the item, so that the restart is not idleness (an interface
                that keeps leases: its admin renew; the netd's own lease: until now + lease_s; an exclusive interface without leases: a claim
                in the agent's name restarts its idle clock, as `grant` does; an ask: its take restarts) -> 'renewed' | 'lost' (the agent no
                longer holds it) | 'kept' (the renewal failed; the lease runs on as it was) | 'none'
Events: ctx_mark {agent, item, via, seq, rotate[, gap_left_s]}, ctx_measure {agent, item, seq, ctx, tokens, decision, where, after_s},
ctx_fresh {agent, item, seq, note, lease, after_s}; ctx_keep_failed. Off (every configuration but net12): no state, no files, no endpoint."""
import json, os, re
from . import core, gateway as gwy
from .core import LOCK, log

DIR = ''                                              # RUN/kb/ctxrot while the key is on, else ''
DECISIONS = ('rotate', 'below', 'gap', 'fresh')


def init():
    global DIR
    DIR = ''
    if not core.on('ctx_new_item'): return
    DIR = os.path.join(os.path.dirname(core.NETDIR), 'ctxrot'); os.makedirs(DIR, exist_ok=True)
    M = core.S.setdefault('ctxm', {})
    for k in ('held', 'seq', 'rot', 'mark'): M.setdefault(k, {})
    core.POSTS['/ctx'] = report


def M(): return core.S['ctxm']
def safe(aid): return re.sub(r'[^A-Za-z0-9._-]', '_', str(aid))
def path(aid): return os.path.join(DIR, safe(aid), 'mark')


def on_lease(aid, key, now, via):   # (LOCK) a write lease of aid on item key starts: mark aid if it never held key
    if not DIR or not aid or '@' in str(aid): return
    key = str(key); held = M()['held'].setdefault(aid, set())
    if key in held: return
    held.add(key); seq = M()['seq'][aid] = M()['seq'].get(aid, 0) + 1
    last = M()['rot'].get(aid); gap = last is not None and now - last < core.C['ctx_new_item_gap_s']
    m = {'seq': seq, 't': round(now, 2), 'item': key, 'via': via, 'tokens': int(core.C['ctx_new_item_tokens']),
         'gap_s': int(core.C['ctx_new_item_gap_s']), 'rotate': not gap}
    M()['mark'][aid] = m
    try:
        p = path(aid); os.makedirs(os.path.dirname(p), exist_ok=True); tmp = f'{p}.tmp-{os.getpid()}'
        with open(tmp, 'w') as f: f.write(json.dumps(m) + '\n')
        os.replace(tmp, p)
    except OSError as e:
        log('error', where='ctx_mark', agent=aid, item=key, err=f'{type(e).__name__}: {e}'[:200]); return
    log('ctx_mark', agent=aid, item=key, via=via, seq=seq, rotate=not gap,
        **({'gap_left_s': round(last + core.C['ctx_new_item_gap_s'] - now)} if gap else {}))


def report(aid, d):   # POST /ctx from aid's launcher -> reply
    op = str(d.get('op') or ''); now = core.now()
    seq = d.get('seq') if isinstance(d.get('seq'), int) and not isinstance(d.get('seq'), bool) else None
    with LOCK:
        m = M()['mark'].get(aid) or {}
        same = bool(m) and seq == m.get('seq')
        item = m['item'] if same else str(d.get('item') or '')[:200]
        after = round(now - m['t'], 1) if same else None
        if op == 'measure':
            dec = str(d.get('decision') or '')
            if dec not in DECISIONS: return {'ok': False, 'error': f'decision: one of {", ".join(DECISIONS)}'}
            ctx = d.get('ctx') if isinstance(d.get('ctx'), int) and not isinstance(d.get('ctx'), bool) else None
            if dec == 'rotate': M()['rot'][aid] = now
            log('ctx_measure', agent=aid, item=item, seq=seq, ctx=ctx, tokens=m.get('tokens') if same else None, decision=dec,
                where=str(d.get('where') or '')[:20], after_s=after)
            return {'ok': True}
    if op == 'fresh':
        lease = keep(aid, item, now)
        with LOCK: log('ctx_fresh', agent=aid, item=item, seq=seq, note=str(d.get('note') or '')[:20], lease=lease, after_s=after)
        return {'ok': True, 'lease': lease}
    return {'ok': False, 'error': f'unknown op {op!r}'}


def keep(aid, k, now):   # (outside LOCK) the fresh session starts: aid's lease on item k counts from now
    from . import asks, leases
    if not k: return 'none'
    with LOCK:
        if k.startswith('#'):
            try: m = asks.mem(int(k[1:]))
            except ValueError: m = None
            if not (asks.live(m) and m['status'] == 'taken' and m.get('taker') == aid): return 'lost'
            m['lease_t'] = now; return 'renewed'
        g = gwy.sub_get(k, gwy.subgoals())
        if g is None or leases.writer(g, now) != aid: return 'lost'
        if g.get('lease_netd'):
            r = leases.W()['nl'].get(k)
            if r: r['until'] = max(r['until'], now + leases.L_s())
            return 'renewed'
        by_lease = leases.lease_gw(g)
    try: r = gwy.admin('POST', '/lease', {'item': k, 'op': 'renew', 'agent': aid}) if by_lease else gwy.api(aid, {'cmd': 'claim', 'item': k}, timeout=120)
    except Exception as e: r = {'error': f'task interface unreachable ({type(e).__name__})'}
    with LOCK:
        if not isinstance(r, dict) or 'error' in r:
            log('ctx_keep_failed', agent=aid, item=k, err=str((r or {}).get('error') if isinstance(r, dict) else r)[:200]); return 'kept'
        if not by_lease: leases.W()['act'][(aid, k)] = core.now()
        gwy.refresh(); return 'renewed'
