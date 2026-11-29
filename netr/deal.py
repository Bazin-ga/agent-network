"""Deal (mechanism 10) and dormancy / stop (13). An agent that holds nothing is dealt the first free item: on a goal whose judge is hidden
by tier (then fewer holders in the same block, fewer offers standing to others, age; folded and waiting items are not offered, items under
an open saturated / blocked / cannot hypothesis come last), offered only; elsewhere among the items dealt to the fewest others, the blocks
with the fewest writers first, drawn by value (the interface's remaining value x the expected progress of the effort put in), and at release
taken for the agent. USEFUL SLOTS = free items + free asks + writers + takers (an open item of a hidden-judge goal not done: every slot);
the gate releases max(3, useful) at the opening and wakes a sleeper while useful > online; DORMANCY SUGGESTED to the excess agents that hold
nothing; `net sleep`; all asleep with no work for 20 min -> kb/net/STOP. Events: gate_join, gate_open, gate_held, open_release, deal,
deal_shown, staff, sleep_suggested, w_sleep, sleep, asleep, wake, network_stop."""
import collections, hashlib, random
from . import core, gateway as gwy
from .core import LOCK, log

OPEN_MIN, STOP_S = 3, 1200


def init():
    for k, v in (('deal', {}), ('staff_t', 0.0), ('all_asleep_since', None), ('stopped', False), ('track', {})): core.S.setdefault(k, v)
    core.command('sleep')(cmd_sleep)
def track(sg, now):   # (LOCK) a sub-goal's progress (the interface's count rose) and holder changes feed the effort records (visible judge)
    from . import effort
    for g in sg:
        if gwy.hidden(g): continue
        k, lv, p = g['item'], g.get('progress') or 0, g.get('holder') or None; t = core.S['track'].setdefault(k, {'lv': lv, 'h': None})
        if lv > t['lv']:
            t['lv'] = lv; effort.on_progress(k, now)
            if t['h']: core.agent(t['h'])['last_contrib'] = now
        if p != t['h']: effort.on_pilot(k, t['h'], p, now); t['h'] = p
def demand(sg, now):
    from . import effort
    return [g for g in sg if g['state'] not in gwy.DONE and (not effort.stalled(g['item']) or g.get('holder') or effort.retry_open(g['item'], now))]
def work_asks(sg):
    from . import board, plan
    return [m for m in board.live_asks() if (board.value(m, sg) > 0 if m['sub'] == plan.goal() else board.value(m, sg) >= board.FLOOR)]
def items(sg, now, aid=''):   # every open work item, most valuable first: (v, kind, key, obj)
    from . import board, effort
    its = [(gwy.sub_value(g), 'sub', g['item'], g) for g in demand(sg, now) if not gwy.open_item(g)] + [(board.value(m, sg), 'ask', m['id'], m) for m in work_asks(sg)]
    its = [(v * effort.p(k if kind == 'sub' else f'#{k}', now) if v > 0 and not gwy.hidden_key(k if kind == 'sub' else f'#{k}', sg) else v, kind, k, o) for v, kind, k, o in its]
    return sorted(its, key=lambda it: (-round(it[0], 2), hashlib.sha256(f'{aid}|{it[2]}'.encode()).hexdigest()))
def staff(sg, now):   # (LOCK) the useful slots and who is busy
    from . import board, plan
    free = [g for g in demand(sg, now) if board.writer(g, now) is None and gwy.sub_value(g) > 0 and not gwy.open_item(g)]
    fa = [m for m in work_asks(sg) if m['status'] == 'open']; wsub = [g for g in sg if board.writer(g, now)]
    wask = [m for m in board.live_asks() if m['status'] == 'taken']
    st = {'free': free, 'free_asks': fa, 'wsub': wsub, 'wask': wask, 'useful': len(free) + len(fa) + len(wsub) + len(wask),
          'busy': {board.writer(g, now) for g in wsub} | {m['taker'] for m in wask} | plan.planning()}
    if any(gwy.open_item(g) and gwy.hidden(g) and not gwy.sub_done(g) for g in sg): st['useful'] = max(st['useful'], core.A.count); st['open_work'] = True
    return st
def excess(sg, now):   # (LOCK) -> (the excess agents asked to sleep, staff, online)
    on = core.online_agents(); st = staff(sg, now); ex = len(on) - st['useful']
    if ex <= 0 or not core.on('dormancy'): return [], st, on
    return sorted((x for x in on if x not in st['busy']), key=lambda x: core.S['agents'][x].get('last_contrib') or core.S['agents'][x].get('released') or 0)[:ex], st, on
def staff_event(sg, now):   # (LOCK) every staff_s
    from . import effort
    if now - core.S['staff_t'] < core.C['staff_s']: return
    core.S['staff_t'] = now; s = staff(sg, now); on = core.online_agents()
    log('staff', online=len(on), dormant=sum(1 for a in core.S['agents'].values() if a.get('sleeping')), useful=s['useful'], free=len(s['free']),
        free_asks=len(s['free_asks']), writers=len(s['wsub']), ask_writers=len(s['wask']), busy=len(s['busy'] & set(on)), effort=effort.fields(sg, now),
        work={'free': len(s['free']), 'free_asks': len(s['free_asks']), 'writers': len(s['wsub']), 'ask_writers': len(s['wask'])},
        renew={'phase': 'early' if effort.untried_for('', sg, now) else 'late', 'due': sorted(k for k, r in effort.R()['rec'].items() if r['state'] == 'due')})


# ------------------------------------------------------------- the gate
def gate_open(aid, now, **kw):
    S = core.S
    if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
    a = core.agent(aid)
    if not a.get('released'): a['released'] = now; log('gate_open', agent=aid, **kw)
def gate(aid):   # (LOCK) -> released / woken now?
    from . import board, plan
    a = core.agent(aid); now = core.now(); S = core.S
    r = plan.gate(aid, now)
    if r is not None: return r
    if a.get('sleeping'):
        if not a.get('asleep_t'): a['asleep_t'] = now; log('asleep', agent=aid)
        sg = gwy.subgoals()
        if sg: board.tick(now, sg)
        useful = staff(sg, now)['useful'] if sg else 0
        sleepers = sorted((x for x, b in S['agents'].items() if b.get('sleeping')), key=lambda x: S['agents'][x]['sleeping'])
        on = len(core.online_agents()); k = min(useful - on, core.A.count - on)
        if k > 0 and aid in sleepers[:k]:
            a['sleeping'] = a['asleep_t'] = None; a['woken'] = now; log('wake', agent=aid, useful=useful, online=on); deal_at_gate(aid, now, 'wake', sg); return True
        return False
    if a.get('released'): return True
    sg = gwy.subgoals()
    if not sg: gate_open(aid, now); return True
    if not core.on('dormancy'): gate_open(aid, now, opening='all'); deal_at_gate(aid, now, 'release', sg); return True
    H = S['held']; st = staff(sg, now); on = len(core.online_agents()); cap = min(core.A.count, max(OPEN_MIN, st['useful']))
    q = [x for x, _ in sorted(list(H.items()) + ([] if aid in H else [(aid, now)]), key=lambda kv: (kv[1], kv[0]))]
    if on < cap and aid in q[:cap - on]:
        if aid in H: log('open_release', agent=aid, waited_s=round(now - H.pop(aid), 1), useful=st['useful'], online=on, cap=cap)
        gate_open(aid, now, opening='useful'); deal_at_gate(aid, now, 'release', sg); return True
    if aid not in H:
        H[aid] = now
        if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
        log('gate_held', agent=aid, useful=st['useful'], online=on, cap=cap, queue=len(q))
    return False


# ------------------------------------------------------------- the dealer
def stands(aid, d, now): return bool(d) and not d.get('done') and now - d['t'] < core.C['deal_win_s'] and core.is_online(aid)
def deal_done(aid, now, why):   # (LOCK) aid's offer stops counting (it holds, delivered, went dormant)
    d = core.S['deal'].get(aid)
    if d and not d.get('done'): d['done'] = (now, why)
def dealable(sg, now, aid, skip=None):
    from . import board
    return [it for it in items(sg, now, aid) if (it[1] == 'sub' and it[2] != skip and it[0] > 0 and it[3].get('holder') in (None, aid))
            or (it[1] == 'ask' and it[3]['status'] == 'open' and not board.authored(it[3], aid))]
def tier_key(m):   # (LOCK) on a hidden-judge goal: tier, then fewer claimers on related items (same block / parent), then age
    from . import board
    rel = sum(1 for x in board.live_asks() if x['status'] == 'taken' and x['id'] != m['id'] and ((m.get('plan_block') and x.get('plan_block') == m.get('plan_block'))
              or (m.get('parent') and x.get('parent') == m.get('parent'))))
    return (-board.TIERS.get(m.get('tier', 'mid'), 2), rel, m['open_t'], m['id'])
def deal(aid, now, site, sg=None, skip=None, only=None):   # (LOCK) ONE item for aid
    from . import board, plan
    S = core.S; sg = gwy.subgoals() if sg is None else sg
    Cs = dealable(sg, now, aid, skip) if sg else []
    if only is not None: Cs = [it for it in Cs if it[2] in only]
    cnt = collections.Counter((d['kind'], d['key']) for x, d in S['deal'].items() if x != aid and stands(x, d, now))
    if Cs and all(it[1] == 'ask' and gwy.hidden_key(f"#{it[2]}", sg) for it in Cs):
        Cs = [it for it in Cs if board.offer_ok(it[3])]
        pick = min(Cs, key=lambda it: (1 if board.hyp_open(it[3]) else 0,) + (lambda k: (k[0], k[1], cnt[(it[1], it[2])], k[2], k[3]))(tier_key(it[3]))) if Cs else None
        least = len(Cs)
    elif Cs:
        m = min(cnt[(it[1], it[2])] for it in Cs); pool = plan.spread([it for it in Cs if cnt[(it[1], it[2])] == m], now, sg); least = len(pool)
        pick = random.Random(f'{aid}|{now:.3f}|{site}').choices(pool, weights=[max(1e-9, it[0]) for it in pool])[0]
    else: pick = None
    if not pick: S['deal'].pop(aid, None); log('deal', agent=aid, site=site, item=None, pool=0); return None
    others = sorted(x for x, d in S['deal'].items() if x != aid and stands(x, d, now) and (d['kind'], d['key']) == (pick[1], pick[2]))
    d = S['deal'][aid] = {'kind': pick[1], 'key': pick[2], 't': now, 'site': site, 'others': others, 'V': round(pick[0], 4), 'shown': 0, 'done': None}
    log('deal', agent=aid, site=site, kind=pick[1], item=pick[2], v=round(pick[0], 4), pool=len(Cs), least=least, dealt_before=cnt[(pick[1], pick[2])], others=others,
        **({'tier': pick[3].get('tier', 'mid')} if pick[1] == 'ask' and gwy.hidden_key(f"#{pick[2]}", sg) else {}))
    return d
def deal_name(d): return d['key'] if d['kind'] == 'sub' else f"#{d['key']}"
def deal_at_gate(aid, now, site, sg, only=None):   # (LOCK) at release (or 'moved') the dealt item becomes aid's on a visible-judge goal; offered elsewhere
    from . import board
    if not sg or not core.on('board'): return None
    for _ in range(3):
        d = deal(aid, now, site, sg, only=only)
        if not d or site not in ('release', 'moved'): return d
        if d['kind'] == 'ask':
            m = board.mem(d['key'])
            if gwy.hidden_key(f"#{d['key']}", sg): return d
            if m and m['status'] == 'open' and not board.lease_of(aid, sg, now): board.set_taken(aid, m, now, sg, via='moved' if site == 'moved' else 'deal'); d['taken'] = True; return d
        else:
            g = gwy.sub_get(d['key'], sg); r = board.grant(d['key'], aid, g) if g else {'error': 'gone'}
            if 'error' not in r: board.lease_start(aid, d['key'], now, 'moved' if site == 'moved' else 'deal'); d['taken'] = True; d['done'] = None; gwy.refresh(); return d
            log('take_failed', agent=aid, item=d['key'], via='deal', err=str(r.get('error'))[:200])
        gwy.refresh(); sg = gwy.subgoals(); d['done'] = (now, 'not taken')
    return None
def offer_lines(aid, now, sg, skip=None, only=None):   # (LOCK) an agent that holds nothing: STARTING POINT / NEXT ITEM, or how to claim on an open goal
    from . import live, plan, seat
    if live.stuck(aid) or seat.busy(aid) or aid in plan.planning() or not core.on('board'): return []
    d = core.S['deal'].get(aid); free = {(it[1], it[2]) for it in dealable(sg, now, aid, skip)} if sg else set()
    if only is not None: free = {f for f in free if f[1] in only}
    if not (stands(aid, d, now) and (d['kind'], d['key']) in free and not d.get('taken')): d = deal(aid, now, 'stale' if d else 'offer', sg, skip, only) if free else None
    if d and stands(aid, d, now) and not d.get('taken'):
        d['shown'] += 1
        if d['shown'] == 1: log('deal_shown', agent=aid, site=d['site'], item=d['key'], via='view')
        from . import effort
        ek = d['key'] if d['kind'] == 'sub' else f"#{d['key']}"; why = 'untried' if effort.untried(ek, now) else f"{effort.E(ek, now) / 60:.0f} writer-min since its last progress"
        return [f"{'STARTING POINT' if d['site'] == 'release' else 'NEXT ITEM'}: {deal_name(d)} is free (v={d['V']:.2f}, {why}; dealt to you so that agents who choose now do not all pick the same) — "
                f"start from it unless you have a clear reason not to: `net take {d['key']}`."]
    og = [g for g in sg if gwy.open_item(g) and gwy.hidden(g) and not gwy.sub_done(g)]
    return [f"NO FREE PART: claim what you will do in one step: `net claim \"<what you will do>\"` (it creates the item); on {og[0]['item']} you deliver what you have claimed."] if og else []
def offer_text(aid, now, skip=None):   # (LOCK) the offer appended to a reply, or ''
    from . import board, effort
    sg = gwy.subgoals()
    if not sg or board.lease_of(aid, sg, now): return ''
    L = offer_lines(aid, now, sg, skip, effort.offer_only(aid, skip) if skip else None); return ('\n' + '\n'.join(L)) if L else ''


# ------------------------------------------------------------- sleep and the stop rule
def cmd_sleep(aid, args):   # always accepted: the agent's lease (its note = the handoff note) and claim end
    from . import board
    if not core.on('dormancy'): return 'not in this run: nobody goes dormant here; keep working (the run ends at its time limit).'
    now = core.now(); note = str(args.get('note') or '').strip(); ended = []
    with LOCK:
        sg = gwy.subgoals(); mine = board.lease_of(aid, sg, now); a = core.agent(aid)
        if not a.get('released'): return 'error: you have not been released yet'
        if mine and mine[0] == 'sub' and 'error' not in board.end_lease(mine[1], aid, gwy.sub_get(mine[1], sg), note): board.lease_ended(mine[1], now, 'asleep'); ended.append(mine[1]); gwy.refresh()
        log('w_sleep', agent=aid, ended=ended, excess=aid in excess(sg, now)[0] if sg else False, note=note[:300])
        a['sleeping'] = now; a['asleep_t'] = None; log('sleep', agent=aid, note=note[:300])
        h = board.held(aid)
        if h: board.reopen(h, now); log('drop', agent=aid, ask=h['id'], why='sleep')
    return ('ok: you are dormant from the end of this turn: end your turn now (no further tool calls). Your slot is kept; you are woken when there is more work '
            'worth doing than agents online.' + (f" Your item #{h['id']} went back to open." if h else '') + (f' Your lease on {ended[0]} ended.' if ended else ''))
def stop_rule(sg, now):   # (LOCK) all released agents asleep and no work worth doing for 20 min -> kb/net/STOP
    S = core.S; rel = [x for x, a in S['agents'].items() if a.get('released')]
    if rel and all(S['agents'][x].get('asleep_t') for x in rel) and not demand(sg, now) and not work_asks(sg):
        S['all_asleep_since'] = S['all_asleep_since'] or now
        if now - S['all_asleep_since'] >= STOP_S and not S['stopped']: S['stopped'] = True; open(f'{core.NETDIR}/STOP', 'w').write(f'{now}\n'); log('network_stop', agents=len(rel))
    else: S['all_asleep_since'] = None
