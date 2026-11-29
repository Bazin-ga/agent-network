"""The write lease must be renewed while untried items exist (config 'renew', net12; research/agent-net-2026-11-13/net12-spec.md 2 and 2b).
Phase EARLY for a writer = at least one item that can be dealt to it is untried (not done, no counted effort: effort.untried); LATE = none.
EARLY: when the writer's own counted effort on its item since the item's last progress reaches T (effort.T_s: renew_t_s, adaptive), the lease
is DUE (`renew_due`): an untried item is dealt to the writer as the offer, and the LEASE DUE line (`LEASE DUE: <item>: <E> min of your effort
without progress while <n> items have not been tried yet. Keep it only if ...`) goes to its views (a YOU line while DUE), its news (the next
`net` reply) and -- with renew_gw -- the pass-through: EVERY write of the writer on that item (an action / reset, a judged delivery) is
refused there and not forwarded (it costs no action) until the lease is kept or given back. The grace renew_grace_s starts when the line is
first shown (`renew_shown` via refusal | view | news). `net keep <item> "<reason>"` (>= 20 characters) clears DUE at once (`renew_keep`: reason,
E, n); the next DUE comes after another T of the writer's effort; whether the item progressed within that T is logged (`renew_outcome`).
`net release` clears it (`renew_release`; the reply offers an untried item). No keep and no release within the grace: the netd ends the lease
(leases.end_lease, note "moved: no progress in <E> min" + the writer's own file; `lease_end how=moved`) and deals + takes an untried item for
the writer (a STARTING POINT taken in its name), news `MOVED: <item> -> <new item>` (`renew_move`); a later action of the mover on its old item
is answered with why (`renew_moved_refusal`). LATE: no DUE (a DUE lease lapses back: `renew_late`)."""
import json, math
from . import core, gateway as gwy
from .core import LOCK, log, short, hhmm

KEEP_MIN = 20
WRITES = ('act', 'reset', 'submit')   # the writes through the task interface that a DUE lease refuses


def init():
    if not core.on('renew'): return
    core.S.setdefault('renew', {'rec': {}, 'moved': {}, 'n': {'dues': 0, 'keeps': 0, 'moves': 0, 'releases': 0, 'lates': 0, 'refusals': 0}})
    core.command('keep')(cmd_keep)
    core.every(lambda: core.C['tick_s'], loop, 'renew_loop')


def R(): return core.S['renew']
def ekey(kind, key): return key if kind == 'sub' else f'#{key}'
def iname(kind, key): return key if kind == 'sub' else f'ask #{key}'
def written(sg, now):   # (LOCK) every item written now: [(effort key, kind, key, writer)]
    from . import asks, leases
    out = [(g['item'], 'sub', g['item'], w) for g in sg for w in [leases.writer(g, now)] if w]
    return out + [(f"#{m['id']}", 'ask', m['id'], m['taker']) for m in asks.live_asks() if m['status'] == 'taken' and m.get('taker')]
def untried(aid, sg, now, skip=None):   # (LOCK) the untried items that can be dealt to aid -> [(kind, key)]
    from . import effort, staffing
    return [(kind, key) for _v, kind, key, _o in staffing.dealable(sg, now, aid, skip) if effort.untried(ekey(kind, key), now)]
def phase(sg, now): return 'early' if untried('', sg, now) else 'late'   # (LOCK) for the staff event: some free item is untried
def give_back(kind, key): return f'`net release {key} "<note>"`' if kind == 'sub' else f'`net drop {key}`'
def new_rec(w, kind, key, lp): return {'agent': w, 'kind': kind, 'key': key, 'lp': lp, 'base': 0.0, 'state': 'idle', 'keeps': 0, 'shown': None, 'via': [], 'refusals': 0, 'kept': None}


def loop():
    with LOCK:
        now = core.now(); sg = gwy.subgoals()
        if sg: tick(now, sg)
def tick(now, sg):   # (LOCK)
    from . import effort
    Rr = R()['rec']; live = set()
    for ek, kind, key, w in written(sg, now):
        live.add(ek); r = Rr.get(ek); lp = effort.last_progress(ek)
        if r and (r['agent'] != w or r['lp'] != lp):
            end(ek, now, 'progress' if r['agent'] == w else 'writer'); r = None
        if r is None: r = Rr[ek] = new_rec(w, kind, key, lp)
        E, T = effort.own(ek, w, now), effort.T_s()
        if r['kept'] and E >= r['kept']['E'] + T:   # a keep's outcome: no progress within another T of the writer's effort
            outcome(ek, r, now, False, 'no progress within T')
        if r['state'] == 'due':
            if not untried(w, sg, now, key if kind == 'sub' else None):   # every item has been tried meanwhile: LATE, the writer keeps it
                r['state'] = 'idle'; R()['n']['lates'] += 1; log('renew_late', item=ek, agent=w, shown=r['shown'] is not None); continue
            if r['shown'] is None and r.get('queued') and r['text'] not in core.S['news'].get(w, []): shown(ek, r, now, 'news')
            if r['shown'] is not None and now - r['shown'] >= core.C['renew_grace_s']: move(ek, r, now, sg)
            continue
        if E >= r['base'] + T:
            un = untried(w, sg, now, key if kind == 'sub' else None)
            if un: due(ek, r, now, sg, E, T, un)
    for ek in [x for x in Rr if x not in live]: end(ek, now, 'released')
def outcome(ek, r, now, progressed, how):   # (LOCK) `renew_outcome` of the last keep
    k = r['kept']; r['kept'] = None
    log('renew_outcome', item=ek, agent=k['agent'], progressed=progressed, how=how, kept_at=round(k['t'], 2), after_min=round((now - k['t']) / 60, 1),
        E_keep_min=round(k['E'] / 60, 1), reason=k['reason'][:300])
def end(ek, now, how):   # (LOCK) the record ends: the item progressed, another writes it, or the writer gave it back
    r = R()['rec'].pop(ek, None)
    if not r: return
    if r['kept']: outcome(ek, r, now, how == 'progress', 'progress' if how == 'progress' else f'lease ended ({how})')
    if r['state'] == 'due':
        if how == 'released': R()['n']['releases'] += 1; log('renew_release', item=ek, agent=r['agent'], shown=r['shown'] is not None, after_s=round(now - r['t'], 1), refusals=r['refusals'])
        else: log('renew_cleared', item=ek, agent=r['agent'], how=how, after_s=round(now - r['t'], 1))
def due(ek, r, now, sg, E, T, un):   # (LOCK) the lease is DUE: the LEASE DUE line, an untried item dealt as the offer
    from . import staffing
    w, kind, key = r['agent'], r['kind'], r['key']
    d = staffing.deal(w, now, 'renew', sg, skip=key if kind == 'sub' else None, only=[k for _, k in un])
    offer = d['key'] if d else un[0][1]; okind = d['kind'] if d else un[0][0]; nm = iname(kind, key)
    r['text'] = (f"LEASE DUE: {nm}: {E / 60:.0f} min of your effort without progress while {len(un)} items have not been tried yet. Keep it only if you can "
                 f"say why the next minutes will pay off: `net keep {key} \"<reason>\"` (renews for another {T / 60:.0f} min); otherwise give it back with a "
                 f"note ({give_back(kind, key)}) and take NEXT ITEM: {iname(okind, offer)}. (No keep and no give-back within {core.C['renew_grace_s'] / 60:.0f} "
                 f"min of this notice: the network gives {nm} back for you and moves you to an untried item.)")
    r.update(state='due', t=now, E=E, T=T, offer=offer, shown=None, via=[], refusals=0, queued=True); R()['n']['dues'] += 1
    core.news(w, r['text'])
    log('renew_due', item=ek, agent=w, E_min=round(E / 60, 1), T_s=round(T, 1), untried=len(un), offer=offer, keeps=r['keeps'])
def left(r, now): return max(0, math.ceil((core.C['renew_grace_s'] - (now - r['shown'])) / 60))   # minutes of the grace left (shown)
def shown(ek, r, now, via):   # (LOCK) the LEASE DUE line reached the writer: the first time starts the grace
    if via not in r['via']:
        r['via'].append(via); log('renew_shown', item=ek, agent=r['agent'], via=via, first=r['shown'] is None, after_s=round(now - r['t'], 1))
    if r['shown'] is None: r['shown'] = now
def move(ek, r, now, sg):   # (LOCK) no keep, no release within the grace: the lease ends, an untried item is taken for the writer
    from . import asks, effort, files, leases, staffing
    w, kind, key = r['agent'], r['kind'], r['key']; E = effort.own(ek, w, now)
    if kind == 'sub':
        g = gwy.sub_get(key, sg); d = files.dossier(key)
        note = f"moved: no progress in {E / 60:.0f} min" + (f" — {w}'s file v{d['v']}: {short(d['text'], 140)}" if d and d['author'] == w else '')
        res = leases.end_lease(key, w, g, note)
        if 'error' in res:
            log('renew_move_failed', item=ek, agent=w, err=str(res.get('error'))[:200]); r['shown'] = now; return   # tried again after another grace
        leases.mark_rel(key, 'moved', now); leases.lease_ended(key, now, 'moved'); gwy.refresh(); sg = gwy.subgoals(); staffing.track(sg, now)
    else:
        m = asks.mem(key)
        if m and m['status'] == 'taken' and m.get('taker') == w: asks.reopen(m, now); log('drop', agent=w, ask=key, why='moved')
    un = untried(w, sg, now, key if kind == 'sub' else None)
    only = [r['offer']] if any(k == r['offer'] for _, k in un) else [k for _, k in un]
    d = staffing.deal_at_gate(w, now, 'moved', sg, only=only) if only else None
    to = staffing.deal_name(d) if d and d.get('taken') else None
    R()['rec'].pop(ek, None); R()['n']['moves'] += 1
    if r['kept']: outcome(ek, r, now, False, 'moved')
    R()['moved'][w] = {'from': key, 'kind': kind, 'to': to, 't': now, 'E': E}
    log('renew_move', item=ek, agent=w, E_min=round(E / 60, 1), T_s=round(effort.T_s(), 1), to=d['key'] if d and d.get('taken') else None,
        dealt=d['key'] if d else None, untried=len(un), shown_s=round(now - r['shown'], 1), via=r['via'], refusals=r['refusals'])
    core.news(w, f"MOVED: {iname(kind, key)} → {to or 'nothing yet'}: no keep and no give-back within {core.C['renew_grace_s'] / 60:.0f} min of the LEASE DUE "
                 f"notice, so the network gave {iname(kind, key)} back for you (its note: \"moved: no progress in {E / 60:.0f} min\")"
                 + (f"; you write {to} now (STARTING POINT, taken for you: an item nobody has tried yet)." if to else "; `net view` shows the free items."))
def offer_only(aid, k):   # (LOCK) the reply to the release of a DUE lease offers an untried item (staffing.offer_text)
    r = next((x for x in R()['rec'].values() if x['agent'] == aid and x['state'] == 'due' and x['kind'] == 'sub' and x['key'] == k), None)
    if not r: return None
    un = untried(aid, gwy.subgoals(), core.now(), skip=k)
    return [key for _, key in un] or None


def cmd_keep(aid, args):   # `net keep <item> "<reason>"`: the writer renews its item for another T of its effort; a DUE lease is cleared at once
    from . import effort, leases, staffing
    raw, why = str(args.get('item') or '').strip(), core.one_line(args.get('why'))
    if not raw: return 'error: net keep <item> "<why the next minutes will pay off>"'
    kind, key = ('ask', int(raw.lstrip('#'))) if raw.lstrip('#').isdigit() else ('sub', raw)
    with LOCK:
        now = core.now(); sg = gwy.subgoals(); mine = leases.lease_of(aid, sg, now)
        if mine != (kind, key): return f"error: you do not write {iname(kind, key)}" + (f" (you write {leases.lease_text(*mine)})" if mine else '')
        if len(why) < KEEP_MIN: return f'error: say why the next minutes will pay off (at least {KEEP_MIN} characters): net keep {raw} "<reason>"'
        ek = ekey(kind, key); r = R()['rec'].get(ek)
        if r is None: r = R()['rec'][ek] = new_rec(aid, kind, key, effort.last_progress(ek))
        E, T = effort.own(ek, aid, now), effort.T_s(); was = r['state']; un = untried(aid, sg, now, key if kind == 'sub' else None)
        if was == 'due':
            N = core.S['news'].get(aid) or []
            if r.get('text') in N: N.remove(r['text'])
            staffing.deal_done(aid, now, 'keep')
        if r['kept']: outcome(ek, r, now, False, 'kept again')
        r.update(base=E, state='idle', shown=None, via=[]); r['keeps'] += 1; R()['n']['keeps'] += 1
        r['kept'] = {'t': now, 'E': E, 'reason': why, 'agent': aid}
        log('renew_keep', agent=aid, item=ek, reason=why[:300], E_min=round(E / 60, 1), untried=len(un), T_s=round(T, 1), due=was == 'due',
            refusals=r['refusals'], keeps=r['keeps'])
        return (f"ok: you keep {iname(kind, key)}: the network asks again after another {T / 60:.0f} min of your effort without progress (at {(E + T) / 60:.0f} "
                "min); your reason is logged. Progress on it resets the count.")


def you_lines(aid, now):   # (LOCK) the LEASE DUE line of the view while DUE (its news line is taken out first: shown here once)
    out = []
    for ek, r in R()['rec'].items():
        if r['agent'] != aid or r['state'] != 'due': continue
        N = core.S['news'].get(aid) or []
        if r['text'] in N: N.remove(r['text'])
        shown(ek, r, now, 'view')
        out.append(r['text'] + f" [{left(r, now)} min left]")
    return out
def fields(sg, now):   # (LOCK) the 'staff' event's renew terms
    return {'phase': phase(sg, now), 'due': sorted(k for k, r in R()['rec'].items() if r['state'] == 'due'), **R()['n']}


class Hook:   # pass-through: every write of a DUE lease's writer on its item is refused (not forwarded); a moved writer is told why
    @staticmethod
    def pre(rq):
        if not rq.agent or not core.C.get('renew_gw') or rq.cmd not in WRITES: return None
        k = gwy.base(rq.item) if rq.cmd != 'submit' else rq.item
        with LOCK:
            r = R()['rec'].get(k)
            if not r or r['state'] != 'due' or r['agent'] != rq.agent: return None
            now = core.now(); shown(k, r, now, 'refusal'); r['refusals'] += 1; R()['n']['refusals'] += 1
            txt = r['text'] + f" [{left(r, now)} min left]"
        return {'error': txt + f" This request was NOT sent to the task (nothing was counted): every write on {k} is refused until you "
                               f"keep it or give it back."}
    @staticmethod
    def post(rq, code, data):
        from . import leases
        if not rq.agent or code != 200: return data
        mv = R()['moved'].get(rq.agent)
        if not mv or mv['kind'] != 'sub': return data
        k = gwy.base(rq.item) if rq.cmd in ('act', 'reset', 'claim', 'release') else rq.item
        if k != mv['from'] or core.now() - mv['t'] > 1800: return data
        try: rep = json.loads(data)
        except Exception: return data
        if not isinstance(rep, dict) or 'error' not in rep: return data
        with LOCK:
            if leases.writer(gwy.sub_get(k, gwy.subgoals()), core.now()) == rq.agent: return data
            log('renew_moved_refusal', item=k, agent=rq.agent, cmd=rq.cmd)
        rep['error'] = (f"MOVED: the network gave {k} back for you at {hhmm(mv['t'])} after {mv['E'] / 60:.0f} min of your effort without progress while "
                        f"untried items waited; " + (f"you write {mv['to']} now (`net view`). " if mv['to'] else '`net view` shows the free items. ')
                        + f"To take {k} again you need a reason that the next minutes will pay off (`net take {k}`, then `net keep`). (Nothing was counted.)")
        return json.dumps(rep).encode()
