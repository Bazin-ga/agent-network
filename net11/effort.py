"""Counted effort per item (net12; active with stall='effort', alloc='marginal', renew or handover='queue'). A TENURE is one writer's
stretch on an item: a sub-goal's holder as the netd sees it (staffing.track: the task interface's summaries) or an ask's taker. A tenure
counts once it has lasted stint_min_s (120 s); the same writer re-taking the item within stint_min_s, with nobody between, continues its
tenure. EFFORT since the item's last progress = the counted writer-seconds after it (all writers, or one writer's own). From it:
  p        the expected progress per unit of effort now: 1 while E <= T, else T / E (floor 0.1); an untried item (no counted effort) has 1
  T        renew_t_s; once the run has 12 progress events with counted effort, its own p75 of the progressing writer's effort, clamped
  untried  no counted effort and no progress yet (the RENEW phase EARLY: some dealable item is untried)
  STALL    (stall='effort') at the end of a counted tenure without progress: effort since the last progress >= stall_effort_s by >= 2
           distinct writers with >= stall_writer_min_s each -> stalled; a retry slot 30 min after it, doubling after each counted tenure that
           ends without progress while stalled; progress resets everything. A tenure ends for good stint_min_s after its last stretch (or
           when another writer takes the item): the merge rule; its end is evaluated as of that time (offline reference: stall-src/resim.py).
Events: `stall` {op: fire | retry_failed, item, at, W, writers}."""
from . import core, gateway as gwy
from .core import LOCK, log

ADAPT_N, P_FLOOR, PROG_SLACK, RETRY_S = 12, 0.1, 5, 1800


def active():
    C = core.C
    return C.get('stall') == 'effort' or C.get('alloc') == 'marginal' or bool(C.get('renew')) or C.get('handover') == 'queue'
def init():
    if not active(): return
    core.S.setdefault('eff', {'items': {}, 'samples': []})
    core.every(lambda: core.C['tick_s'], loop, 'effort_loop')


def EF(): return core.S['eff']
def rec(k):
    R = EF()['items']; r = R.get(k)
    if r is None: r = R[k] = {'lp': None, 'ten': [], 'tried': False, 'stall': False, 'rf': 0, 'le': None, 'fired': None, 'n_prog': 0}
    return r
def floor_s(): return core.C['stint_min_s']
def dur(t, now): return (now if t['end'] is None else t['end']) - t['start']
def counted(t, now): return dur(t, now) >= floor_s()
def _ov(a0, a1, b0, b1): return max(0.0, min(a1, b1) - max(a0, b0))


# ------------------------------------------------------------- observations (staffing.track for sub-goals; the loop for asks)
def on_progress(k, now):   # (LOCK) the item progressed (its progress count rose: an accepted improvement): a sample for T, then everything resets
    r = rec(k); T = r['ten']; cur = T[-1] if T else None
    if cur is not None and (cur['end'] is None or now - cur['end'] <= PROG_SLACK):
        cur['prog'] = True; x = own(k, cur['agent'], now)
        if x > 0: EF()['samples'].append(round(x, 1))
    r['lp'], r['stall'], r['rf'], r['le'] = now, False, 0, None; r['n_prog'] += 1
    r['tried'] = True   # an item that progressed has been tried, even if no tenure on it reached stint_min_s (work prepared while
                        # reading, then taken, delivered and accepted within a short tenure)
def on_pilot(k, old, new, now):   # (LOCK) the writer of k changed from old to new (either may be None)
    r = rec(k); T = r['ten']
    if old:   # its open tenure ends (the last one of its own: robust to overlapping records)
        t = next((t for t in reversed(T) if t['agent'] == old and t['end'] is None), None)
        if t: t['end'] = now
    if not new: return
    last = T[-1] if T else None
    if last and last['agent'] == new and not last['final'] and last['end'] is not None and now - last['end'] <= floor_s():
        last['end'] = None; last['parts'] += 1; return   # the same writer within the merge window: its tenure continues
    for t in T:
        if t['end'] is not None and not t['final']: finalize(k, t, now)   # somebody else takes it: the previous tenure ended for good
    T.append({'agent': new, 'start': now, 'end': None, 'prog': False, 'final': False, 'parts': 1})


def finalize(k, t, now):   # (LOCK) a tenure ended for good: the stall rule at its end (stall='effort')
    t['final'] = True; r = rec(k)
    if not counted(t, now): return
    r['tried'] = True
    if t['prog'] and r['lp'] is not None and t['start'] < r['lp'] <= t['end'] + PROG_SLACK: return   # it made the progress
    if str(k).startswith('#'): return   # an ask: no stall rule (it expires / is dropped by the asks' own rules)
    if r['stall']:
        r['rf'] += 1; r['le'] = t['end']
        log('stall', op='retry_failed', item=k, agent=t['agent'], at=round(t['end'], 2), retry_fails=r['rf'], minutes=round(dur(t, now) / 60, 1)); return
    W, ws = writers_since(k, t['end'])
    n = sorted(x for x, s in ws.items() if s >= core.C['stall_writer_min_s'])
    if W >= core.C['stall_effort_s'] and len(n) >= 2:
        r['stall'], r['le'], r['rf'] = True, t['end'], 0; r['fired'] = r['fired'] or t['end']
        log('stall', op='fire', item=k, agent=t['agent'], at=round(t['end'], 2), W=round(W / 60, 1), writers={x: round(s / 60, 1) for x, s in ws.items()}, counted=n)


def loop():
    with LOCK: tick(core.now())
def tick(now):   # (LOCK) tenures past the merge window end for good; asks: the taker is the writer
    from . import asks
    for k, r in EF()['items'].items():
        for t in r['ten']:
            if t['end'] is not None and not t['final'] and now - t['end'] > floor_s(): finalize(k, t, now)
            elif not r['tried'] and counted(t, now): r['tried'] = True
    for m in core.S.get('mems', []):
        if not asks.is_ask(m): continue
        k = f"#{m['id']}"; w = m.get('taker') if asks.live(m) and m['status'] == 'taken' else None
        r = EF()['items'].get(k); cur = r['ten'][-1]['agent'] if r and r['ten'] and r['ten'][-1]['end'] is None else None
        if w != cur and (w or r): on_pilot(k, cur, w, now)


# ------------------------------------------------------------- what the mechanisms read
def writers_since(k, upto):   # (LOCK) -> (counted seconds since the last progress up to `upto`, {writer: its counted seconds})
    r = rec(k); a = r['lp'] if r['lp'] is not None else float('-inf'); W, ws = 0.0, {}
    for t in r['ten']:
        if not counted(t, upto): continue
        ov = _ov(t['start'], upto if t['end'] is None else min(t['end'], upto), a, upto)
        if ov > 0: W += ov; ws[t['agent']] = ws.get(t['agent'], 0.0) + ov
    return W, ws
def E(k, now): return writers_since(k, now)[0] if k in EF()['items'] else 0.0   # (LOCK) all writers
def own(k, aid, now): return writers_since(k, now)[1].get(aid, 0.0) if k in EF()['items'] else 0.0   # (LOCK) one writer's own
def last_progress(k): r = EF()['items'].get(k); return r['lp'] if r else None
def untried(k, now=None):   # no counted effort on k yet, and no progress (on_progress marks it tried)
    r = EF()['items'].get(k)
    if r is None: return True
    if not r['tried'] and any(counted(t, now or core.now()) for t in r['ten']): r['tried'] = True
    return not r['tried']
def pct(xs, q):   # linear-interpolated percentile (stall-src/stall_lib.py)
    xs = sorted(xs); i = (len(xs) - 1) * q; f = int(i); c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (i - f)
def T_s():   # renew_t_s; the run's own p75 of the effort that preceded a progress once it has ADAPT_N samples, clamped
    S = EF()['samples']; C = core.C
    if len(S) < ADAPT_N: return float(C['renew_t_s'])
    return min(float(C['renew_t_max_s']), max(float(C['renew_t_min_s']), pct(S, 0.75)))
def adaptive(): return len(EF()['samples']) >= ADAPT_N
def p(k, now):   # (LOCK) the expected progress per unit of effort now
    e, T = E(k, now), T_s()
    return 1.0 if e <= T else max(P_FLOOR, T / e)


# ------------------------------------------------------------- stall by effort (stall='effort'; staffing.stalled & co. read these)
def stalled(k): r = EF()['items'].get(k); return bool(r and r['stall'])
def retry_wait(k): r = EF()['items'].get(k) or {}; return RETRY_S * 2 ** min(r.get('rf', 0), 6)
def retry_open(k, now): r = EF()['items'].get(k) or {}; return now - (r.get('le') or 0) >= retry_wait(k)
def retry_in(k, now): r = EF()['items'].get(k) or {}; return int((retry_wait(k) - (now - (r.get('le') or 0))) // 60) + 1
def stall_text(): return f"{int(core.C['stall_effort_s'] / 60)} writer-min by >= 2 writers without progress"


def fields(sg, now):   # (LOCK) the 'staff' event's effort terms
    items = [g['item'] for g in sg if g.get('state') not in gwy.DONE] + [k for k in EF()['items'] if k.startswith('#')]
    W = {k: round(E(k, now) / 60, 1) for k in items if k in EF()['items']}
    return {'T_s': round(T_s(), 1), 'adaptive': adaptive(), 'samples': len(EF()['samples']), 'untried': sorted(k for k in items if not k.startswith('#') and untried(k, now)),
            'stalled': sorted(k for k in items if stalled(k)), 'W_min': {k: v for k, v in sorted(W.items(), key=lambda kv: -kv[1]) if v > 0}}
