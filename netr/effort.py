"""Effort-stop (mechanism 11; only on items whose judge is visible: elsewhere there is no progress signal). One sentence: once your effort on an
item exceeds this run's typical time to progress without progress, you are offered an untried item; to stay you give a reason; once every
item has been tried nobody is asked. Effort = counted writer-seconds since the item's last progress (a tenure counts from stint_min_s; the
same writer back within stint_min_s continues it). T = renew_t_s, then the run's own p75 of the effort before a progress (12 samples),
clamped to renew_t_min_s..renew_t_max_s. DUE: an untried item is offered, the LEASE DUE line reaches the writer (views, news, and the
pass-through refuses its writes on the item); `net keep <item> "<reason>"` renews for another T; no keep or give-back within renew_grace_s:
the lease ends and an untried item is taken for the writer. p = 1 while E <= T else T / E (floor 0.1) weights the dealer. A sub-goal with
stall_effort_s of effort by >= 2 writers without progress is stalled: dealt again after a retry slot (30 min, doubling).
Events: stall, renew_due, renew_shown, renew_keep, renew_outcome, renew_move, renew_release, renew_cleared, renew_late, renew_moved_refusal."""
import json, math
from . import core, gateway as gwy
from .core import LOCK, log, short, hhmm

ADAPT_N, P_FLOOR, PROG_SLACK, RETRY_S, KEEP_MIN = 12, 0.1, 5, 1800, 20


def init():
    core.S.setdefault('eff', {'items': {}, 'samples': []}); core.S.setdefault('renew', {'rec': {}, 'moved': {}})
    core.command('keep')(cmd_keep if core.on('effort') else lambda aid, args: 'not in this run: nobody is asked to renew a lease here.')
    if core.on('effort'): gwy.HOOKS.append(Hook)
def EF(): return core.S['eff']
def rec(k): return EF()['items'].setdefault(k, {'lp': None, 'ten': [], 'tried': False, 'stall': False, 'rf': 0, 'le': None})
def counted(t, now): return ((now if t['end'] is None else t['end']) - t['start']) >= core.C['stint_min_s']
def on_progress(k, now):   # (LOCK) the item progressed: a sample for T, then everything resets
    r = rec(k); cur = r['ten'][-1] if r['ten'] else None
    if cur is not None and (cur['end'] is None or now - cur['end'] <= PROG_SLACK):
        cur['prog'] = True; x = own(k, cur['agent'], now)
        if x > 0: EF()['samples'].append(round(x, 1))
    r.update(lp=now, stall=False, rf=0, le=None, tried=True)
def on_pilot(k, old, new, now):   # (LOCK) the writer of k changed
    T = rec(k)['ten']
    if old:
        t = next((t for t in reversed(T) if t['agent'] == old and t['end'] is None), None)
        if t: t['end'] = now
    if not new: return
    last = T[-1] if T else None
    if last and last['agent'] == new and not last['final'] and last['end'] is not None and now - last['end'] <= core.C['stint_min_s']: last['end'] = None; return
    for t in T:
        if t['end'] is not None and not t['final']: finalize(k, t, now)
    T.append({'agent': new, 'start': now, 'end': None, 'prog': False, 'final': False})
def finalize(k, t, now):   # (LOCK) a tenure ended for good: the stall rule at its end (sub-goals)
    t['final'] = True; r = rec(k)
    if not counted(t, now): return
    r['tried'] = True
    if (t['prog'] and r['lp'] is not None and t['start'] < r['lp'] <= t['end'] + PROG_SLACK) or str(k).startswith('#'): return
    if r['stall']: r['rf'] += 1; r['le'] = t['end']; log('stall', op='retry_failed', item=k, agent=t['agent'], retry_fails=r['rf']); return
    W, ws = writers_since(k, t['end'])
    if W >= core.C['stall_effort_s'] and sum(1 for s in ws.values() if s >= core.C['stall_writer_min_s']) >= 2:
        r.update(stall=True, le=t['end'], rf=0); log('stall', op='fire', item=k, agent=t['agent'], W=round(W / 60, 1), writers={x: round(s / 60, 1) for x, s in ws.items()})
def writers_since(k, upto):   # (LOCK) -> (counted seconds since the last progress, {writer: seconds})
    r = rec(k); a = r['lp'] if r['lp'] is not None else float('-inf'); W, ws = 0.0, {}
    for t in r['ten']:
        if not counted(t, upto): continue
        ov = max(0.0, min(upto if t['end'] is None else min(t['end'], upto), upto) - max(t['start'], a))
        if ov > 0: W += ov; ws[t['agent']] = ws.get(t['agent'], 0.0) + ov
    return W, ws
def E(k, now): return writers_since(k, now)[0] if k in EF()['items'] else 0.0
def own(k, aid, now): return writers_since(k, now)[1].get(aid, 0.0) if k in EF()['items'] else 0.0
def untried(k, now):
    r = EF()['items'].get(k)
    if r is None: return True
    if not r['tried'] and any(counted(t, now) for t in r['ten']): r['tried'] = True
    return not r['tried']
def T_s():
    S, C = sorted(EF()['samples']), core.C
    if len(S) < ADAPT_N: return float(C['renew_t_s'])
    i = (len(S) - 1) * 0.75; f = int(i); c = min(f + 1, len(S) - 1); q = S[f] + (S[c] - S[f]) * (i - f)
    return min(float(C['renew_t_max_s']), max(float(C['renew_t_min_s']), q))
def p(k, now): e, T = E(k, now), T_s(); return 1.0 if e <= T or not core.on('effort') else max(P_FLOOR, T / e)
def stalled(k): return bool((EF()['items'].get(k) or {}).get('stall')) and core.on('effort')
def retry_open(k, now): r = EF()['items'].get(k) or {}; return now - (r.get('le') or 0) >= RETRY_S * 2 ** min(r.get('rf', 0), 6)
def fields(sg, now): return {'T_s': round(T_s(), 1), 'samples': len(EF()['samples']), 'stalled': sorted(k for k in EF()['items'] if stalled(k)),
                             'untried': sorted(g['item'] for g in sg if g['state'] not in gwy.DONE and not gwy.hidden(g) and untried(g['item'], now)),
                             'W_min': {k: round(E(k, now) / 60, 1) for k in EF()['items'] if E(k, now) > 0}}


# ------------------------------------------------------------- the loop: tenures, asks' takers, DUE / keep / move
def R(): return core.S['renew']
def tick(now, sg):   # (LOCK)
    from . import board, deal
    if not core.on('effort'): return
    for k, r in EF()['items'].items():
        for t in r['ten']:
            if t['end'] is not None and not t['final'] and now - t['end'] > core.C['stint_min_s']: finalize(k, t, now)
    for m in core.S.get('mems', []):
        if not board.is_ask(m) or gwy.hidden_key(m['sub'], sg): continue
        k = f"#{m['id']}"; w = m.get('taker') if board.live(m) and m['status'] == 'taken' else None; r = EF()['items'].get(k)
        cur = r['ten'][-1]['agent'] if r and r['ten'] and r['ten'][-1]['end'] is None else None
        if w != cur and (w or r): on_pilot(k, cur, w, now)
    live = set()
    written = [(g['item'], 'sub', g['item'], w) for g in sg for w in [board.writer(g, now)] if w and not gwy.hidden(g)]
    written += [(f"#{m['id']}", 'ask', m['id'], m['taker']) for m in board.live_asks() if m['status'] == 'taken' and m.get('taker') and not gwy.hidden_key(m['sub'], sg)]
    for ek, kind, key, w in written:
        live.add(ek); r = R()['rec'].get(ek); lp = rec(ek)['lp']
        if r and (r['agent'] != w or r['lp'] != lp): end(ek, now, 'progress' if r['agent'] == w else 'writer'); r = None
        if r is None: r = R()['rec'][ek] = {'agent': w, 'kind': kind, 'key': key, 'lp': lp, 'base': 0.0, 'state': 'idle', 'keeps': 0, 'shown': None, 'kept': None}
        e, T = own(ek, w, now), T_s(); un = untried_for(w, sg, now, key if kind == 'sub' else None)
        if r['kept'] and e >= r['kept']['E'] + T: outcome(ek, r, now, False, 'no progress within T')
        if r['state'] == 'due':
            if not un: r['state'] = 'idle'; log('renew_late', item=ek, agent=w, shown=r['shown'] is not None)
            elif r['shown'] is not None and now - r['shown'] >= core.C['renew_grace_s']: move(ek, r, now, sg)
        elif e >= r['base'] + T and un: due(ek, r, now, sg, e, T, un)
    for ek in [x for x in R()['rec'] if x not in live]: end(ek, now, 'released')
def untried_for(aid, sg, now, skip=None):
    from . import deal
    return [(kind, key) for _v, kind, key, _o in deal.dealable(sg, now, aid, skip) if not gwy.hidden_key(key if kind == 'sub' else f'#{key}', sg) and untried(key if kind == 'sub' else f'#{key}', now)]
def iname(kind, key): return key if kind == 'sub' else f'#{key}'
def outcome(ek, r, now, progressed, how):
    k = r['kept']; r['kept'] = None
    log('renew_outcome', item=ek, agent=k['agent'], progressed=progressed, how=how, after_min=round((now - k['t']) / 60, 1), reason=k['reason'][:300])
def end(ek, now, how):
    r = R()['rec'].pop(ek, None)
    if not r: return
    if r['kept']: outcome(ek, r, now, how == 'progress', 'progress' if how == 'progress' else f'lease ended ({how})')
    if r['state'] == 'due': log('renew_release' if how == 'released' else 'renew_cleared', item=ek, agent=r['agent'], how=how, after_s=round(now - r['t'], 1))
def due(ek, r, now, sg, e, T, un):
    from . import deal
    d = deal.deal(r['agent'], now, 'renew', sg, skip=r['key'] if r['kind'] == 'sub' else None, only=[k for _, k in un])
    offer = (d['kind'], d['key']) if d else un[0]; nm = iname(r['kind'], r['key'])
    r['text'] = (f"LEASE DUE: {nm}: {e / 60:.0f} min of your effort without progress while {len(un)} items have not been tried yet. Keep it only if you can say why the "
                 f"next minutes will pay off: `net keep {r['key']} \"<reason>\"`; otherwise give it back with a note and take NEXT ITEM: {iname(*offer)}. (No keep and no "
                 f"give-back within {core.C['renew_grace_s'] / 60:.0f} min of this notice: the network gives {nm} back for you and moves you to an untried item.)")
    r.update(state='due', t=now, offer=offer[1], shown=None, via=[]); core.news(r['agent'], r['text'])
    log('renew_due', item=ek, agent=r['agent'], E_min=round(e / 60, 1), T_s=round(T, 1), untried=len(un), offer=offer[1], keeps=r['keeps'])
def shown(ek, r, now, via):
    if via not in r.setdefault('via', []): r['via'].append(via); log('renew_shown', item=ek, agent=r['agent'], via=via, first=r['shown'] is None)
    if r['shown'] is None: r['shown'] = now
def move(ek, r, now, sg):   # (LOCK) no keep, no give-back within the grace: the lease ends, an untried item is taken for the writer
    from . import board, deal
    w, kind, key = r['agent'], r['kind'], r['key']; e = own(ek, w, now)
    if kind == 'sub':
        res = board.end_lease(key, w, gwy.sub_get(key, sg), f"moved: no progress in {e / 60:.0f} min")
        if 'error' in res: r['shown'] = now; return
        board.lease_ended(key, now, 'moved'); gwy.refresh(); sg = gwy.subgoals()
    else:
        m = board.mem(key)
        if m and m['status'] == 'taken' and m.get('taker') == w: board.reopen(m, now); log('drop', agent=w, ask=key, why='moved')
    un = untried_for(w, sg, now, key if kind == 'sub' else None); only = [r['offer']] if any(k == r['offer'] for _, k in un) else [k for _, k in un]
    d = deal.deal_at_gate(w, now, 'moved', sg, only=only) if only else None; to = deal.deal_name(d) if d and d.get('taken') else None
    R()['rec'].pop(ek, None); R()['moved'][w] = {'from': key, 'kind': kind, 'to': to, 't': now, 'E': e}
    log('renew_move', item=ek, agent=w, E_min=round(e / 60, 1), to=d['key'] if d and d.get('taken') else None, untried=len(un), refusals=r.get('refusals', 0), shown_s=round(now - r['shown'], 1))
    core.news(w, f"MOVED: {iname(kind, key)} → {to or 'nothing yet'}: no keep and no give-back within {core.C['renew_grace_s'] / 60:.0f} min of the LEASE DUE notice, so the "
                 f"network gave it back for you" + (f"; you write {to} now (an item nobody has tried yet)." if to else "; `net view` shows the free items."))
def offer_only(aid, k):   # (LOCK) giving back a DUE lease: the reply offers an untried item
    r = next((x for x in R()['rec'].values() if x['agent'] == aid and x['state'] == 'due' and x['key'] == k), None)
    return [key for _, key in untried_for(aid, gwy.subgoals(), core.now(), skip=k)] or None if r else None
def cmd_keep(aid, args):
    from . import board, deal
    raw, why = str(args.get('item') or '').strip(), core.one_line(args.get('why'))
    if not raw: return 'error: net keep <item> "<why the next minutes will pay off>"'
    kind, key = ('ask', int(raw.lstrip('#'))) if raw.lstrip('#').isdigit() else ('sub', raw); ek = iname(kind, key)
    with LOCK:
        now = core.now(); sg = gwy.subgoals()
        if gwy.hidden_key(ek, sg): return f"ok: not needed here: nobody is asked to renew {ek} (its interface hides its judge); keep working on it."
        if board.lease_of(aid, sg, now) != (kind, key): return f"error: you do not write {ek}"
        if len(why) < KEEP_MIN: return f'error: say why the next minutes will pay off (at least {KEEP_MIN} characters): net keep {raw} "<reason>"'
        r = R()['rec'].setdefault(ek, {'agent': aid, 'kind': kind, 'key': key, 'lp': rec(ek)['lp'], 'base': 0.0, 'state': 'idle', 'keeps': 0, 'shown': None, 'kept': None})
        e, T = own(ek, aid, now), T_s(); was = r['state']
        if was == 'due' and r.get('text') in (core.S['news'].get(aid) or []): core.S['news'][aid].remove(r['text'])
        if r['kept']: outcome(ek, r, now, False, 'kept again')
        r.update(base=e, state='idle', shown=None, via=[], kept={'t': now, 'E': e, 'reason': why, 'agent': aid}); r['keeps'] += 1; deal.deal_done(aid, now, 'keep')
        if kind == 'ask': board.mem(key)['lease_t'] = now
        log('renew_keep', agent=aid, item=ek, reason=why[:300], E_min=round(e / 60, 1), T_s=round(T, 1), due=was == 'due', keeps=r['keeps'], refusals=r.get('refusals', 0)); r['refusals'] = 0
        return f"ok: you keep {ek}: the network asks again after another {T / 60:.0f} min of your effort without progress. Progress on it resets the count."
def you_lines(aid, now):   # (LOCK) the LEASE DUE line of the view while DUE
    out = []
    for ek, r in R()['rec'].items():
        if r['agent'] != aid or r['state'] != 'due': continue
        if r['text'] in (core.S['news'].get(aid) or []): core.S['news'][aid].remove(r['text'])
        shown(ek, r, now, 'view'); out.append(r['text'] + f" [{max(0, math.ceil((core.C['renew_grace_s'] - (now - r['shown'])) / 60))} min left]")
    return out


class Hook:   # every write of a DUE lease's writer on its item is refused (not forwarded); a moved writer is told why
    @staticmethod
    def pre(rq):
        if not rq.agent or rq.cmd not in ('act', 'reset', 'submit'): return None
        k = gwy.base(rq.item) if rq.cmd != 'submit' else rq.item
        with LOCK:
            r = R()['rec'].get(k)
            if not r or r['state'] != 'due' or r['agent'] != rq.agent or gwy.open_item(gwy.sub_get(k, gwy.subgoals())): return None
            now = core.now(); shown(k, r, now, 'refusal'); r['refusals'] = r.get('refusals', 0) + 1
        return {'error': r['text'] + f" This request was NOT sent to the task (nothing was counted): every write on {k} is refused until you keep it or give it back."}
    @staticmethod
    def post(rq, code, data):
        from . import board
        mv = R()['moved'].get(rq.agent) if rq.agent and code == 200 else None
        k = gwy.base(rq.item) if rq.cmd in ('act', 'reset', 'claim', 'release') else rq.item
        if not mv or mv['kind'] != 'sub' or k != mv['from'] or core.now() - mv['t'] > 1800: return data
        try: rep = json.loads(data)
        except Exception: return data
        if not isinstance(rep, dict) or 'error' not in rep: return data
        with LOCK:
            if board.writer(gwy.sub_get(k, gwy.subgoals()), core.now()) == rq.agent: return data
            log('renew_moved_refusal', item=k, agent=rq.agent, cmd=rq.cmd)
        rep['error'] = (f"MOVED: the network gave {k} back for you at {hhmm(mv['t'])} after {mv['E'] / 60:.0f} min of your effort without progress while untried items waited; "
                        + (f"you write {mv['to']} now. " if mv['to'] else '`net view` shows the free items. ') + f"To take {k} again: `net take {k}`, then `net keep`. (Nothing was counted.)")
        return json.dumps(rep).encode()
    @staticmethod
    def done(rq): pass
