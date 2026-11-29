"""Context rotation (mechanism 14): when an agent starts on an item it never held, the netd marks it (RUN/kb/ctxrot/<agent>/mark = {seq, t, item,
via, tokens, gap_s, rotate}); its launcher (not part of this package) measures the session within ~15 s and, above `tokens`, closes it and continues
in a fresh session from a handoff note for that item (at most one rotation per gap_s). On an item whose judge is hidden the mark waits for the
agent's first accepted delivery on it. The launcher reports on POST /ctx: op 'measure' (rotate | below | gap | fresh | released) and op 'fresh'
(the netd renews the agent's claim on the item so the restart is not idleness). Events: ctx_mark, ctx_release, ctx_measure, ctx_fresh."""
import json, os, re
from . import core, gateway as gwy
from .core import LOCK, log

DIR = ''
DECISIONS = ('rotate', 'below', 'gap', 'fresh', 'released')


def init():
    global DIR
    DIR = os.path.join(os.path.dirname(core.NETDIR), 'ctxrot'); os.makedirs(DIR, exist_ok=True)
    M = core.S.setdefault('ctxm', {})
    for k in ('held', 'seq', 'rot', 'mark', 'measured', 'after'): M.setdefault(k, {})
    core.POSTS['/ctx'] = report
def M(): return core.S['ctxm']
def write(aid, m):
    p = os.path.join(DIR, re.sub(r'[^A-Za-z0-9._-]', '_', str(aid)), 'mark'); os.makedirs(os.path.dirname(p), exist_ok=True); tmp = f'{p}.tmp-{os.getpid()}'
    with open(tmp, 'w') as f: f.write(json.dumps(m) + '\n')
    os.replace(tmp, p)
def on_lease(aid, key, now, via):   # (LOCK) aid starts on item key: mark it if it never held key
    if not aid or '@' in str(aid): return
    key = str(key); held = M()['held'].setdefault(aid, set())
    if via != 'delivery' and not key.startswith('seat-round-') and gwy.hidden_key(key):   # wait for its first accepted delivery there
        if key not in held: M()['after'][aid] = key
        return
    if key in held: return
    held.add(key); seq = M()['seq'][aid] = M()['seq'].get(aid, 0) + 1; last = M()['rot'].get(aid); gap = last is not None and now - last < core.C['ctx_gap_s']
    m = M()['mark'][aid] = {'seq': seq, 't': round(now, 2), 'item': key, 'via': via, 'tokens': int(core.C['ctx_tokens']), 'gap_s': int(core.C['ctx_gap_s']), 'rotate': not gap}
    try: write(aid, m)
    except OSError as e: log('error', where='ctx_mark', agent=aid, item=key, err=str(e)[:200]); return
    log('ctx_mark', agent=aid, item=key, via=via, seq=seq, rotate=not gap, **({'gap_left_s': round(last + core.C['ctx_gap_s'] - now)} if gap else {}))
def on_delivery(aid, key, now):   # (LOCK) an accepted delivery: the item aid took gets its mark now
    if M()['after'].get(aid) == str(key): M()['after'].pop(aid); on_lease(aid, key, now, 'delivery')
def on_lease_end(aid, key, now):   # (LOCK) aid's claim on key ended: a mark for it not measured yet is void
    m = M()['mark'].get(aid) if aid else None
    if not m or m['item'] != str(key) or m.get('released') or M()['measured'].get(aid) == m['seq']: return
    m = M()['mark'][aid] = dict(m, rotate=False, released=True)
    try: write(aid, m)
    except OSError: return
    log('ctx_release', agent=aid, item=str(key), seq=m['seq'], after_s=round(now - m['t'], 1))
def report(aid, d):   # POST /ctx from aid's launcher
    from . import board, seat
    op = str(d.get('op') or ''); now = core.now(); seq = d.get('seq') if isinstance(d.get('seq'), int) and not isinstance(d.get('seq'), bool) else None
    with LOCK:
        m = M()['mark'].get(aid) or {}; same = bool(m) and seq == m.get('seq'); item = m['item'] if same else str(d.get('item') or '')[:200]
        after = round(now - m['t'], 1) if same else None
        if op == 'measure':
            dec = str(d.get('decision') or '')
            if dec not in DECISIONS: return {'ok': False, 'error': f'decision: one of {", ".join(DECISIONS)}'}
            if dec == 'rotate': M()['rot'][aid] = now
            if same: M()['measured'][aid] = seq
            log('ctx_measure', agent=aid, item=item, seq=seq, ctx=d.get('ctx') if isinstance(d.get('ctx'), int) else None, tokens=m.get('tokens') if same else None,
                decision=dec, where=str(d.get('where') or '')[:20], after_s=after)
            return {'ok': True}
        if op != 'fresh': return {'ok': False, 'error': f'unknown op {op!r}'}
        lease = 'none'
        if item.startswith('#') and item[1:].isdigit():
            x = board.mem(int(item[1:])); lease = 'lost'
            if board.live(x) and x['status'] == 'taken' and x.get('taker') == aid: x['lease_t'] = now; lease = 'renewed'
        elif item:
            g = gwy.sub_get(item, gwy.subgoals()); lease = 'lost'
            if g is not None and board.writer(g, now) == aid:
                if g.get('lease_netd') and core.S['nl'].get(item): core.S['nl'][item]['until'] = max(core.S['nl'][item]['until'], now + core.C['lease_s']); lease = 'renewed'
                else: lease = 'keep'
        log('ctx_fresh', agent=aid, item=item, seq=seq, note=str(d.get('note') or '')[:20], lease=lease, after_s=after); seat.on_fresh(aid, now)
    if lease == 'keep':   # an interface that keeps leases renews it; an exclusive one restarts its idle clock with a claim in the agent's name
        g = gwy.sub_get(item, gwy.subgoals())
        try: r = gwy.admin('POST', '/lease', {'item': item, 'op': 'renew', 'agent': aid}) if board.lease_gw(g) else gwy.api(aid, {'cmd': 'claim', 'item': item}, timeout=120)
        except Exception as e: r = {'error': str(e)}
        with LOCK:
            lease = 'kept' if 'error' in r else 'renewed'
            if lease == 'renewed' and not board.lease_gw(g): core.S['act'][(aid, item)] = core.now()
    return {'ok': True, 'lease': lease}
