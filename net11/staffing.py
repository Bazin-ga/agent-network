"""People follow the work. Stalls (3 writers in a row without progress; a retry slot after 30 min, doubling), the work worth doing,
USEFUL SLOTS (config useful: 'all' = free items with value + live writers + bounded reader slots; 'work' (M0, net11f, the final staffing) =
free items that are work worth doing + free asks + live writers + live reader claims + reader slots writers asked for; 'tight' (option A) =
free items never tried, improved in the last useful_hot_s or with a retry slot open + live writers + live readers + reader slots writers
asked for), the gate (the opening releases max(3, useful) at once; a sleeper is woken while useful > online), DORMANCY SUGGESTED to the
excess agents that hold nothing, `net sleep` (always accepted), the dealer (config 'deal': at release every agent is dealt a free item,
taken as its write lease; later views offer one, or reader work; a release's reply never offers the item just released), the 'staff' event (N_eff),
and the stop rule. Items are ranked by their value (the task interface's remaining value; an ask's value)."""
import collections, hashlib, random
from . import core, gateway as gwy
from .core import LOCK, log

STALL_N, RETRY_S, STOP_S, OPEN_MIN = 3, 1800, 1200, 3
START = 'start from the item the network gives you, unless you have a clear reason not to'
LOOK = (' Before your first move on it: `net doing "{k}: <what you will try>"` shows what the network already knows from similar items '
        '(findings, tools, who works on them).')
def look_hint(k): return LOOK.format(k=k) if core.on('lookfirst') else ''   # config 'lookfirst' (net11g); '' when off (net11f's lines unchanged)
HELP_TOP, HELP_TOP_END = '<<top>>\n', '<</top>>\n'   # the CLI prints a block between these markers BEFORE its own help (bin/net11)
LOOK_HELP = (HELP_TOP + """look first (each time you start on an item: what the network already knows from similar items):
  net doing "<item>: <what you will try>"     your direction; the answer: who works or worked on similar things, plus the most
                                              relevant findings and tools of every item
  net search "<query>" [--all]                the network's findings (your board + global findings + your own posts; --all: all)
  net show <id> [--full] | net tool list | net tool get <id>     one finding in full | the shared tool library
""" + HELP_TOP_END)


def init():
    for k, v in (('track', {}), ('all_asleep_since', None), ('stopped', False), ('deal', {}), ('rdeal', {}), ('staff_t', 0.0)): core.S.setdefault(k, v)
    core.command('sleep')(cmd_sleep)


# ------------------------------------------------------------- stalls and the work worth doing
def track(sg, now):   # (LOCK) one stint per holder of a sub-goal; progress = the interface's progress count during it (net12: also the counted effort)
    from . import effort
    T = core.S['track']; E = effort.active()
    P, H = gwy.wk('progress'), gwy.wk('holder')   # the stint record and the 'stint' event copy the interface's fields under its own names
    for g in sg:
        k, lv, p = g['item'], g.get('progress') or 0, g.get('holder') or None
        t = T.get(k)
        if t is None: t = T[k] = {P: lv, H: None, 'start': lv, 'since': None, 'fails': 0, 'last_end': None, 'last_progress': None}
        if lv > t[P]:
            t[P] = lv; t['fails'] = 0; t['last_progress'] = now; t['retry_fails'] = 0
            if t[H]: core.agent(t[H])['last_contrib'] = now
            if E: effort.on_progress(k, now)
        if p != t[H]:
            if E: effort.on_pilot(k, t[H], p, now)
            if t[H]:
                ok = t[P] > t['start']
                if not ok and t['fails'] >= STALL_N: t['retry_fails'] = t.get('retry_fails', 0) + 1
                t['fails'] = 0 if ok else t['fails'] + 1; t['last_end'] = now
                log('stint', **gwy.wire(item=k), agent=t[H], progress=ok, fails=t['fails'], minutes=round((now - (t['since'] or now)) / 60, 1))
            t[H], t['start'], t['since'] = p, t[P], (now if p else None)
def track_of(k): return core.S['track'].get(k) or {}   # (LOCK) the stint record of sub-goal k ({} before its first summary)
def by_effort(): return core.C.get('stall') == 'effort'   # net12: the stall rule by counted effort (effort.py)
def stalled(k):
    if by_effort(): from . import effort; return effort.stalled(k)
    return core.S['track'].get(k, {}).get('fails', 0) >= STALL_N
def retry_wait(k):
    if by_effort(): from . import effort; return effort.retry_wait(k)
    return RETRY_S * 2 ** min(core.S['track'].get(k, {}).get('retry_fails', 0), 6)
def retry_open(k, now):
    if by_effort(): from . import effort; return effort.retry_open(k, now)
    return now - (core.S['track'].get(k, {}).get('last_end') or 0) >= retry_wait(k)
def retry_in(k, now):
    if by_effort(): from . import effort; return effort.retry_in(k, now)
    return int((retry_wait(k) - (now - (core.S['track'][k]['last_end'] or 0))) // 60) + 1
def stall_text():   # how the NETWORK SIZE line names the stall rule
    if by_effort(): from . import effort; return effort.stall_text()
    return f"{STALL_N} writers in a row without progress"
def demand(sg, now): return [g for g in sg if g['state'] not in gwy.DONE and (not stalled(g['item']) or g.get('holder') or retry_open(g['item'], now))]
def tie(aid, key): return hashlib.sha256(f'{aid}|{key}'.encode()).hexdigest()
def items(sg, now, aid=''):   # every open work item, most valuable first: (value, kind, key, obj); equal values ordered per agent
    from . import alloc, asks
    its = [(gwy.sub_value(g), 'sub', g['item'], g) for g in demand(sg, now)] + [(asks.value(m, sg), 'ask', m['id'], m) for m in asks.work_asks(now, sg)]
    if alloc.on(): its = [(alloc.value(kind, key, obj, sg, now) if v > 0 else v, kind, key, obj) for v, kind, key, obj in its]   # net12: share x value x p
    return sorted(its, key=lambda it: (-round(it[0], 2), tie(aid, it[2])))


# ------------------------------------------------------------- useful slots
def staff(sg, now):   # (LOCK)
    from . import asks, leases, readers
    free = [g for g in demand(sg, now) if leases.writer(g, now) is None and gwy.sub_value(g) > 0 and g.get('state') not in gwy.DONE]
    fa = [m for m in asks.work_asks(now, sg) if m['status'] == 'open']
    wsub = [g for g in sg if leases.writer(g, now)]
    wask = [m for m in asks.live_asks() if m['status'] == 'taken']
    slots = {g['item']: readers.slots(g['item'], g, now) for g in wsub}
    for m in wask: slots[f"#{m['id']}"] = readers.slots(f"#{m['id']}", {'item': f"#{m['id']}", 'ask': True, 'state': 'OPEN'}, now)
    busy = {leases.writer(g, now) for g in wsub} | {m['taker'] for m in wask} | {r['agent'] for r in readers.live(now=now)}
    if core.on('plan'): from . import plan; busy |= plan.planning()   # net12: planners at their plan are not asked to sleep
    st = {'free': free, 'free_asks': fa, 'wsub': wsub, 'wask': wask, 'slots': slots, 'busy': busy, 'readers': len(readers.live(now=now)),
          'useful': len(free) + len(fa) + len(wsub) + len(wask) + sum(slots.values())}
    if core.C.get('useful') == 'tight': tighten(st, now)
    elif core.C.get('useful') == 'work': work(st, now)
    return st


# ------------------------------------------------------------- useful='tight' (option A, 2026-11-18): only work that can move counts
# (a) free items never attempted + (b) free items with an accepted improvement in the last useful_hot_s ("hot") + (c) free sub-goals whose
# stall retry slot is open + (d) live writers + (e) live reader claims + (f) one open reader slot per written item whose writer asked for
# help (a live ask of its own on it: `net ask`, or a part of its split) and that no reader holds yet. Asks are items like sub-goals.
def attempted(key):   # an item somebody has written (a lease, a holder, a stint) or taken (an ask)
    from . import asks, leases
    if str(key).startswith('#'): return bool((asks.mem(int(str(key)[1:])) or {}).get('takes'))
    return leases.ever_written(key) or bool(track_of(key).get('last_end'))
def gain_t(key):   # the last accepted improvement of an item: a progress step / accepted delivery; on an ask, a proposal its taker used
    from . import readers
    t = readers.last_prog(key)
    return max(t, readers.used_proposal_t(key)) if str(key).startswith('#') else t
def hot(key, now):
    t = gain_t(key)
    return bool(t) and now - t < core.C['useful_hot_s']
def helped(key, wr):   # the writer wr of item key asked for help on it: a live ask of its own on it (`net ask`, or a part of its split)
    from . import asks
    if not wr: return False
    i = int(str(key)[1:]) if str(key).startswith('#') else None
    return any(m['author'] == wr and (m.get('parent') == i if i is not None else m['sub'] == key) for m in asks.live_asks())
def help_items(st, now):   # (LOCK) (f): the written items whose current writer asked for help on it, no reader holds a claim there, a role is open
    from . import leases, readers
    wr = ([(g['item'], g, leases.writer(g, now)) for g in st['wsub']]
          + [(f"#{m['id']}", {'item': f"#{m['id']}", 'ask': True, 'state': 'OPEN'}, m['taker']) for m in st['wask']])
    return [k for k, g, w in wr if helped(k, w) and not readers.live(k, now=now) and readers.open_roles(k, g, now)]
def tighten(st, now):   # (LOCK) st['useful'] = the tight count; the old count stays in st['tight']['all']
    fs = [g['item'] for g in st['free']]; fk = [f"#{m['id']}" for m in st['free_asks']]
    unt = [k for k in fs + fk if not attempted(k)]
    hotl = [k for k in fs + fk if attempted(k) and hot(k, now)]
    rty = [k for k in fs if attempted(k) and not hot(k, now) and stalled(k) and retry_open(k, now)]
    hlp = help_items(st, now)
    t = st['tight'] = {'untried': len(unt), 'hot': len(hotl), 'retry': len(rty), 'writers': len(st['wsub']) + len(st['wask']), 'readers': st['readers'],
                       'help': len(hlp), 'all': st['useful'], 'hot_min': int(core.C['useful_hot_s'] // 60), 'help_items': hlp}
    st['useful'] = t['untried'] + t['hot'] + t['retry'] + t['writers'] + t['readers'] + t['help']


# ------------------------------------------------------------- useful='work' (M0, net11f; the final staffing of version 11, 2026-11-18)
# The work there is now, no guess about which item will move next: free items that are work worth doing (net11's stall rule: a stalled
# sub-goal counts again when its retry slot opens) + free asks above the floor + live writers of sub-goals + takers of asks + live reader
# claims + (f) one open reader slot per written item whose current writer asked for help (an ask of its own on it, a part of its split),
# not counted once a reader holds a claim there. Idle reader slots and "recent progress" do not count.
def work(st, now):   # (LOCK) st['useful'] = M0's count; the default count stays in st['work']['all']
    hlp = help_items(st, now)
    t = st['work'] = {'free': len(st['free']), 'free_asks': len(st['free_asks']), 'writers': len(st['wsub']), 'ask_writers': len(st['wask']),
                      'readers': st['readers'], 'help': len(hlp), 'help_items': hlp, 'all': st['useful']}
    st['useful'] = t['free'] + t['free_asks'] + t['writers'] + t['ask_writers'] + t['readers'] + t['help']
def useful_what(st):   # what the useful slots are made of (DORMANCY SUGGESTED)
    if st.get('work'): return 'free items, writers, readers, reader slots writers asked for'
    if not st.get('tight'): return 'free items, writers, reader work'
    return f"free items never tried or improved in the last {st['tight']['hot_min']} min, writers, readers, reader slots writers asked for"
def useful_text(st):   # the NETWORK SIZE breakdown of a count other than the default ('work', 'tight')
    if st.get('work'):
        w = st['work']
        return (f"{w['free'] + w['free_asks']} free item(s) + {w['writers'] + w['ask_writers']} writer(s) + {w['readers']} reader(s) + "
                f"{w['help']} reader slot(s) asked for = {st['useful']}")
    t = st['tight']
    return (f"{t['untried']} free item(s) never tried + {t['hot']} improved in the last {t['hot_min']} min + {t['retry']} with a retry slot open + "
            f"{t['writers']} writer(s) + {t['readers']} reader(s) + {t['help']} reader slot(s) asked for = {st['useful']}")
def useful_fields(st):   # the 'staff' / 'wake' event fields of a count other than the default: its terms and the default count ('all')
    if st.get('work'): return {'work': dict(st['work'])}
    return {'tight': {k: v for k, v in st['tight'].items() if k != 'hot_min'}} if st.get('tight') else {}
def excess(sg, now):   # (LOCK) -> (the excess agents asked to sleep, staff, online)
    from . import leases
    on = core.online_agents(); st = staff(sg, now); ex = len(on) - st['useful']
    if ex <= 0: return [], st, on
    pend = leases.pending()
    cand = sorted((x for x in on if x not in st['busy'] and x not in pend),
                  key=lambda x: core.S['agents'][x].get('last_contrib') or core.S['agents'][x].get('released') or 0)
    return cand[:ex], st, on
def staff_event(sg, now):   # (LOCK) every staff_s: N_eff and what the useful slots are made of
    from . import leases
    S = core.S
    if now - S['staff_t'] < core.C['staff_s']: return
    S['staff_t'] = now; s = staff(sg, now); on = core.online_agents(); x = useful_fields(s)
    from . import effort
    if effort.active():   # net12: T, the untried / stalled items and the effort since the last progress (stall by effort), the RENEW phase
        x['effort'] = effort.fields(sg, now)
        if core.on('renew'): from . import renew; x['renew'] = renew.fields(sg, now)
    log('staff', online=len(on), dormant=sum(1 for a in S['agents'].values() if a.get('sleeping')), useful=s['useful'], free=len(s['free']),
        free_asks=len(s['free_asks']), writers=len(s['wsub']), ask_writers=len(s['wask']), reader_slots=sum(s['slots'].values()), readers=s['readers'],
        busy=len(s['busy'] & set(on)), queued=leases.queued_total(), n_eff=len(on), **x)


# ------------------------------------------------------------- the gate
def gate_open(aid, now, opening='useful', **kw):
    S = core.S
    if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
    a = core.agent(aid)
    if not a.get('released'): a['released'] = now; log('gate_open', agent=aid, opening=opening, **kw)
def gate(aid):   # (LOCK) -> released / woken now?
    from . import asks, islands
    a = core.agent(aid); now = core.now(); S = core.S
    if core.on('islands'):
        r = islands.gate(aid, now)
        if r is not None: return r
    if core.on('plan'):   # net12: the planners first; the others start at once, or wait for the final plan (one big goal)
        from . import plan
        r = plan.gate(aid, now)
        if r is not None: return r
    if a.get('sleeping'):
        if not a.get('asleep_t'): a['asleep_t'] = now; log('asleep', agent=aid)
        sg = gwy.subgoals()
        if sg: asks.tick(now, sg)
        st = staff(sg, now) if sg else None; useful = st['useful'] if st else 0
        sleepers = sorted((x for x, b in S['agents'].items() if b.get('sleeping')), key=lambda x: S['agents'][x]['sleeping'])
        on = len(core.online_agents()); k = min(useful - on, core.A.count - on)
        if k > 0 and aid in sleepers[:k]:
            a['sleeping'] = a['asleep_t'] = None; a['woken'] = now; a['woken_reason'] = 'useful'
            log('wake', agent=aid, useful=useful, online=on, free=len(st['free']) + len(st['free_asks']), writers=len(st['wsub']) + len(st['wask']),
                reader_slots=sum(st['slots'].values()), reason='useful', **useful_fields(st))
            deal_safe(aid, now, 'wake', sg)
            return True
        return False
    if a.get('released'): return True
    sg = gwy.subgoals()
    if not sg: gate_open(aid, now); return True   # no task interface: release-all
    H = S['held']; st = staff(sg, now); on = len(core.online_agents()); cap = min(core.A.count, max(OPEN_MIN, st['useful']))
    q = [x for x, _ in sorted(list(H.items()) + ([] if aid in H else [(aid, now)]), key=lambda kv: (kv[1], kv[0]))]
    if on < cap and aid in q[:cap - on]:
        if aid in H: log('open_release', agent=aid, waited_s=round(now - H.pop(aid), 1), useful=st['useful'], online=on, cap=cap)
        gate_open(aid, now); deal_safe(aid, now, 'release', sg)
        return True
    if aid not in H:
        H[aid] = now
        if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
        log('gate_held', agent=aid, useful=st['useful'], online=on, cap=cap, queue=len(q))
    return False


# ------------------------------------------------------------- the dealer: starting points, next items, reader work
def stands(aid, d, now): return bool(d) and not d.get('done') and now - d['t'] < core.C['deal_win_s'] and core.is_online(aid)
def deal_done(aid, now, why):   # (LOCK) aid's deal stops counting (it writes, reads, queues, delivered, went dormant)
    d = core.S['deal'].get(aid)
    if d and not d.get('done'): d['done'] = (now, why)
def dealable(sg, now, aid, skip=None):   # items that can be dealt to aid: not done, not written by another, not its own ask, not taken
    from . import islands                   # (its island's); never `skip`, the sub-goal aid has just given back
    out = []
    for it in items(sg, now, aid):
        v, kind, key, obj = it
        if kind == 'sub' and key == skip: continue
        if kind == 'sub' and (v <= 0 or (obj.get('holder') and obj['holder'] != aid) or (core.on('islands') and not islands.allowed(aid, key))): continue
        if kind == 'ask' and (obj['author'] == aid or obj['status'] != 'open'): continue
        out.append(it)
    return out
def deal(aid, now, site, sg=None, skip=None, only=None):   # (LOCK) ONE item for aid: among those dealt to the fewest others, drawn by value
    S = core.S; sg = gwy.subgoals() if sg is None else sg           # (only: the keys allowed, net12's untried items for RENEW / MOVED)
    C = dealable(sg, now, aid, skip) if sg else []
    if only is not None: C = [it for it in C if it[2] in only]
    if not C: S['deal'].pop(aid, None); log('deal', agent=aid, site=site, item=None, pool=0); return None
    cnt = collections.Counter((d['kind'], d['key']) for x, d in S['deal'].items() if x != aid and stands(x, d, now))
    m = min(cnt[(it[1], it[2])] for it in C); pool = [it for it in C if cnt[(it[1], it[2])] == m]
    if core.on('plan'): from . import plan; pool = plan.spread(pool, now, sg)   # net12: the blocks with the fewest current writers first
    pick = random.Random(f'{aid}|{now:.3f}|{site}').choices(pool, weights=[max(1e-9, it[0]) for it in pool])[0]
    others = sorted(x for x, d in S['deal'].items() if x != aid and stands(x, d, now) and (d['kind'], d['key']) == (pick[1], pick[2]))
    d = S['deal'][aid] = {'kind': pick[1], 'key': pick[2], 't': now, 'site': site, 'others': others, 'V': round(pick[0], 4), 'shown': 0, 'done': None}
    log('deal', agent=aid, site=site, kind=pick[1], item=pick[2], v=round(pick[0], 4), pool=len(C), least=len(pool), dealt_before=m, others=others)
    return d
def deal_name(d): return d['key'] if d['kind'] == 'sub' else f"ask #{d['key']}"
def deal_safe(aid, now, site, sg):
    if not core.on('deal'): return
    try: deal_at_gate(aid, now, site, sg)
    except Exception as e: log('error', where='deal', err=f'{type(e).__name__}: {e}'[:300])
def deal_at_gate(aid, now, site, sg, only=None):   # (LOCK) at release the dealt free item becomes aid's write lease; when woken it is offered
    from . import asks, leases, readers                  # (site 'moved', net12: an untried item taken for a writer the network moved)
    via = 'moved' if site == 'moved' else 'deal'
    for _ in range(3):
        d = deal(aid, now, site, sg, only=only)
        if not d: break
        if site not in ('release', 'moved'): return d
        if d['kind'] == 'ask':
            m = asks.mem(d['key'])
            if m and m['status'] == 'open' and m['author'] != aid and not leases.lease_of(aid, sg, now):
                asks.set_taken(aid, m, now, sg, dealt=True); d['taken'] = True; log('lease_take', agent=aid, item=f"#{m['id']}", via=via)
                from . import ctxmark; ctxmark.on_lease(aid, f"#{m['id']}", now, via); return d   # net12 (ctx_new_item)
        else:
            g = gwy.sub_get(d['key'], sg)
            if g is not None and not readers.verifiers(d['key'], now):   # an item with live cases needs masks first: offered instead
                r = leases.grant(d['key'], aid, g)
                if 'error' not in r:
                    leases.lease_start(aid, d['key'], now, via); d['taken'] = True; d['done'] = None; gwy.refresh(); return d
                log('take_failed', agent=aid, item=d['key'], via='deal', err=str(r.get('error'))[:200])
            elif g is not None: return d
        gwy.refresh(); sg = gwy.subgoals(); d['done'] = (now, 'not taken')
    return None if site == 'moved' else reader_deal(aid, now, site, sg)
def reader_deal(aid, now, site, sg):   # (LOCK) reader work on the most valuable written item with an open role (least dealt)
    from . import leases, readers
    S = core.S; cnt = collections.Counter(d['item'] for x, d in S['rdeal'].items() if x != aid and now - d['t'] < core.C['deal_win_s'])
    C = []
    for g in sg:
        wr = leases.writer(g, now)
        if not wr or wr == aid or g.get('state') in gwy.DONE: continue
        ro = readers.open_roles(g['item'], g, now); nr = len(readers.live(g['item'], now=now))
        if not ro or nr >= core.C['reader_cap']: continue
        C.append((cnt[g['item']], -gwy.sub_value(g) / (1 + nr), g['item'], ro, wr))
    if not C: S['rdeal'].pop(aid, None); log('reader_deal', agent=aid, site=site, item=None); return None
    c = min(C); d = S['rdeal'][aid] = {'item': c[2], 'roles': c[3], 'writer': c[4], 't': now, 'site': site, 'shown': 0}
    log('reader_deal', agent=aid, site=site, item=c[2], roles=c[3], writer=c[4], dealt_before=c[0])
    return d
def offer_lines(aid, now, sg, skip=None, only=None):   # (LOCK) an agent that holds nothing: STARTING POINT / NEXT ITEM (a free item) or READER WORK
    from . import alloc, asks, leases, readers                 # (only, net12: the reply to the release of an item in RENEW offers an untried item)
    if not core.on('deal'): return []
    if core.on('plan'):
        from . import plan
        if aid in plan.planning(): return []   # net12: a planner at its plan is offered nothing (it is dealt an item when its proposal is in)
    S = core.S; d = S['deal'].get(aid)
    free = {(kind, key) for _v, kind, key, _obj in dealable(sg, now, aid, skip)} if sg else set()
    if only is not None: free = {f for f in free if f[1] in only}
    if not (stands(aid, d, now) and (d['kind'], d['key']) in free and not d.get('taken')):
        d = deal(aid, now, 'stale' if d else 'offer', sg, skip, only) if free else None
    if d and stands(aid, d, now) and not d.get('taken'):
        d['shown'] += 1
        if d['shown'] == 1: log('deal_shown', agent=aid, site=d['site'], item=d['key'], via='view')
        why = ''
        if alloc.on():
            o = gwy.sub_get(d['key'], sg) if d['kind'] == 'sub' else asks.mem(d['key'])
            why = f", {alloc.why(d['kind'], d['key'], o, now)}"
        return [f"{'STARTING POINT' if d['site'] == 'release' else 'NEXT ITEM'}: {deal_name(d)} is free (v={d['V']:.2f}{why}; dealt to you so that agents who choose "
                f"now do not all pick the same) — {START}: `net take {d['key']}` makes it your write lease." + look_hint(deal_name(d))]
    rd = S['rdeal'].get(aid)
    if not rd or now - rd['t'] >= core.C['deal_win_s'] or not readers.open_roles(rd['item'], gwy.sub_get(rd['item'], sg), now) or leases.writer(gwy.sub_get(rd['item'], sg), now) in (None, aid):
        rd = reader_deal(aid, now, 'offer', sg)
    if rd:
        g = gwy.sub_get(rd['item'], sg); rd['shown'] += 1
        if rd['shown'] == 1: log('deal_shown', agent=aid, site=rd['site'], item=rd['item'], via='view', reader=True)
        return [f"{'STARTING POINT' if rd['site'] == 'release' else 'READER WORK'}: no item is free for you; {rd['item']} is written by {leases.writer(g, now)} — "
                f"{START}: {readers.roles_text(rd['item'], g, aid, now)}; or `net queue {rd['item']}`." + look_hint(rd['item'])]
    return []
def offer_text(aid, now, skip=None):   # (LOCK) the offer appended to a reply (an agent that holds nothing), or ''; never `skip` (just released)
    from . import leases, readers
    sg = gwy.subgoals()
    if not sg or leases.lease_of(aid, sg, now) or readers.live(agent=aid, now=now): return ''
    only = None
    if core.on('renew') and skip: from . import renew; only = renew.offer_only(aid, skip)   # net12: released in RENEW -> an untried item
    L = offer_lines(aid, now, sg, skip, only)
    return ('\n' + '\n'.join(L)) if L else ''


# ------------------------------------------------------------- sleep and the stop rule
def cmd_sleep(aid, args):   # always accepted: the agent's write lease (its note = the handoff note), reader claim and queue place end
    from . import asks, leases, readers
    now = core.now(); note = str(args.get('note') or '').strip(); ended = []
    with LOCK:
        sg = gwy.subgoals(); mine = leases.lease_of(aid, sg, now)
        readers.end_all(aid, now, 'sleep'); leases.q_leave(aid, now, 'sleep')
        if mine and mine[0] == 'sub':
            g = gwy.sub_get(mine[1], sg); r = leases.end_lease(mine[1], aid, g, note)
            if 'error' not in r: leases.mark_rel(mine[1], 'asleep', now); leases.lease_ended(mine[1], now, 'asleep'); ended.append(mine[1]); gwy.refresh()
        ex = aid in excess(sg, now)[0] if sg else False
        log('w_sleep', agent=aid, ended=ended, excess=ex, note=note[:300])
        a = core.agent(aid)
        if not a.get('released'): return 'error: you have not been released yet'
        a['sleeping'] = now; a['asleep_t'] = None
        log('sleep', agent=aid, note=note[:300], suggested=bool(a.get('suggested_t') and now - a['suggested_t'] < 1800))
        h = asks.held(aid)
        if h: asks.reopen(h, now); log('drop', agent=aid, ask=h['id'], why='sleep')
    out = ('ok: you are dormant from the end of this turn. ' + ('' if ended else 'If you still hold a sub-goal, release it WITH a handoff note now. ')
           + 'Then end your turn (no further tool calls). Your slot is kept; you are woken when there is more work worth doing than agents online.'
           + (f" Your ask #{h['id']} went back to open." if h else ''))
    if ended: out += f" Your lease on {ended[0]} ended" + (' with your note as its handoff note.' if note else '.') + ' Rewrite its file now if you learned something.'
    return out
def stop_rule(sg, now):   # (LOCK) all released agents asleep and no work worth doing for 20 min -> kb/net/STOP
    from . import asks, checks
    S = core.S; rel = [x for x, a in S['agents'].items() if a.get('released')]
    if rel and all(S['agents'][x].get('asleep_t') for x in rel) and not demand(sg, now) and not asks.work_asks(now, sg) and not checks.live_candidates():
        S['all_asleep_since'] = S['all_asleep_since'] or now
        if now - S['all_asleep_since'] >= STOP_S and not S['stopped']:
            S['stopped'] = True; open(f'{core.NETDIR}/STOP', 'w').write(f'{now}\n'); log('network_stop', agents=len(rel))
    else: S['all_asleep_since'] = None
