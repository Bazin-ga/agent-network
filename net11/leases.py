"""Write has an owner (config 'leases'). At most ONE writer per item (a sub-goal or an ask), at most one write lease per agent.
A sub-goal's lease is kept where the task interface keeps it: an interface that keeps leases itself (a claim lasting L, renewed by the
writer's judged deliveries while at most `cap` in a row were not accepted), an exclusive interface without leases (its holder's claim
lapses after idle_s without an action; mirrored here), or, for an interface whose sub-goals are not exclusive (no claims), by the netd
itself with the same rule (it refuses the deliveries of non-writers in the pass-through). An ask's lease is its take. `net take` / `net release` / `net queue`;
a delivery by a non-writer is refused with who writes it, until when and how to help; when a lease ends the item passes to its
queue (proposers first) with its file and note."""
import json, re
from . import core, gateway as gwy
from .core import LOCK, log, short, hhmm, in_min


def init():
    core.S.setdefault('w', {})
    for k, v in (('q', {}), ('wr', {}), ('act', {}), ('pending', {}), ('rel', {}), ('nl', {})): core.S['w'].setdefault(k, v)
    core.command('take')(cmd_take)
    if not core.on('leases'): return
    core.command('release')(cmd_release); core.command('queue')(cmd_queue)
    gwy.PROJECT.append(project)
    core.every(lambda: core.C['tick_s'], loop, 'lease_loop')


def W(): return core.S['w']
def pending(): return W()['pending']
def mark_rel(k, how, now): W()['rel'][k] = {'how': how, 't': now}
def L_s(): return core.C['lease_s']


# ------------------------------------------------------------- writers
def project(sg):   # sub-goals the interface does not make exclusive: the netd's own lease names their holder
    if not any(gwy.nx(g) for g in sg): return sg
    NL, now = W()['nl'], core.now(); out = []
    for g in sg:
        if not gwy.nx(g): out.append(g); continue
        r = NL.get(g['item']); live = r and (r['until'] > now or r['infl'] > 0)
        out.append(dict(g, holder=r['agent'] if live else None, lease_until=(r['until'] if live else None), lease_netd=True))
    return out
def lease_gw(g): return isinstance(g, dict) and 'lease_until' in g   # the lease is kept by the task interface (or the netd's own table)
def writer(g, now=None):   # (LOCK) the writer of sub-goal summary g now, or None
    if not core.on('leases') or not isinstance(g, dict): return None
    p = g.get('holder')
    if not p or '@' in str(p) or g.get('state') in gwy.DONE: return None
    if lease_gw(g): return p   # the interface names the holder only while its lease holds
    now = now or core.now(); A_ = W()['act']; last = A_.get((p, g['item']))
    if last is None: A_[(p, g['item'])] = last = now   # first seen here: its claim counts from now
    return p if now - last < core.C['pilot_idle_s'] else None
def until(g, now):
    if lease_gw(g): return float(g.get('lease_until') or now)
    return (W()['act'].get((g.get('holder'), g['item'])) or now) + core.C['pilot_idle_s']
def ever_written(k): return bool(core.S.get('pilots_ever', {}).get(k))   # somebody has written (piloted) sub-goal k in this run
def sub_of(aid, sg, now=None): return next((g['item'] for g in sg if writer(g, now) == aid), None)
def lease_of(aid, sg, now=None):   # ('sub', k) | ('ask', id) | None
    from . import asks
    k = sub_of(aid, sg, now)
    if k: return ('sub', k)
    h = asks.held(aid); return ('ask', h['id']) if h else None
def lease_text(kind, key): return key if kind == 'sub' else f"ask #{key}"
def name(key): return key if not str(key).startswith('#') else f"ask {key}"
def until_text(g, now):
    u = until(g, now)
    return (f"lease until {hhmm(u)}, {in_min(u, now)}; your judged deliveries renew it" if lease_gw(g) else
            f"your claim holds while you act on it; it lapses after {int(core.C['pilot_idle_s'] / 60)} min without an action")
def grant(k, aid, g):   # give sub-goal k's lease to aid: the netd's table, the interface's admin lease, else a claim in aid's name
    if (g or {}).get('lease_netd'):
        W()['nl'][k] = {'agent': aid, 'until': core.now() + L_s(), 'noacc': 0, 'infl': 0}; return {'ok': True}
    if lease_gw(g):
        r = gwy.admin('POST', '/lease', {'item': k, 'op': 'grant', 'agent': aid})
        if 'http' not in r: return r
    try: r = gwy.api(aid, {'cmd': 'claim', 'item': k}, timeout=120)
    except Exception as e: return {'error': f'gateway unreachable ({type(e).__name__})', 'infra': True}
    if 'error' not in r: W()['act'][(aid, k)] = core.now()
    return r
def end_lease(k, aid, g, note=''):   # end aid's lease on k (dormancy)
    if (g or {}).get('lease_netd'): W()['nl'].pop(k, None); return {'ok': True}
    if lease_gw(g):
        r = gwy.admin('POST', '/lease', {'item': k, 'op': 'end', 'agent': aid, 'note': note})
        if 'http' not in r: return r
    try: return gwy.api(aid, {'cmd': 'release', 'item': k, 'note': note or (g or {}).get('handoff_note') or ''}, timeout=120)
    except Exception as e: return {'error': f'gateway unreachable ({type(e).__name__})'}
def lease_start(aid, k, now, via):   # (LOCK) the netd's record of a new sub-goal lease
    from . import readers, staffing
    st = W(); cur = st['wr'].get(k)
    if cur and cur['agent'] == aid: return
    st['wr'][k] = {'agent': aid, 'since': now, 'n': 0, 'acc': 0, 'via': via}; st['rel'].pop(k, None)
    q_leave(aid, now, 'writes ' + k); readers.end_all(aid, now, 'writes ' + k); staffing.deal_done(aid, now, 'lease')
    core.S['pilots_ever'].setdefault(k, set()).add(aid)
    log('lease_take', agent=aid, item=k, via=via)
    from . import ctxmark; ctxmark.on_lease(aid, k, now, via)   # net12: an item aid never held -> its launcher may rotate it (ctx_new_item)
def lease_ended(k, now, how=None):   # (LOCK) the netd saw the end of sub-goal k's lease
    st = W(); cur = st['wr'].pop(k, None)
    if not cur: return
    rel = st['rel'].pop(k, None); how = how or (rel or {}).get('how') or 'expired'
    log('lease_end', agent=cur['agent'], item=k, how=how, minutes=round((now - cur['since']) / 60, 2), deliveries=cur['n'], accepted=cur['acc'])
    if how == 'expired':
        g = next((x for x in gwy.cached() if x.get('item') == k), None)   # the cached summary (no request): how the lease was kept
        if g is not None and g.get('state') in gwy.DONE:
            core.news(cur['agent'], f"YOUR LEASE ON {k} ENDED at {hhmm(now)}: {k} is done."); return
        if g is not None and 'lease_until' not in g and not gwy.nx(g):   # an exclusive interface without leases: the claim lapsed without an action
            why = f"no action of yours on it for {int(core.C['pilot_idle_s'] / 60)} min"
        else:
            why = ('no judged delivery of yours within its lease' if not cur['n'] else
                   f"{cur.get('noacc', 0)} judged deliveries of yours in a row without an accepted one no longer renewed it" if cur.get('noacc', 0) > core.C['lease_cap'] else
                   'no judged delivery of yours within its lease since your last one')
        core.news(cur['agent'], f"YOUR LEASE ON {k} ENDED at {hhmm(now)} ({why}). Whoever writes {k} next receives its file and note: rewrite "
                                f"the file now if you learned something (`net file {k} --set \"...\"`).")
def takeable(aid, k, g, now):   # (LOCK) -> None if aid may take sub-goal k now, else the refusal text
    from . import islands
    if g is None: return gwy.unknown_sub(k, gwy.subgoals())
    if g.get('state') in gwy.DONE or gwy.sub_value(g) <= 0: return f'error: {k} is done; nothing to write'
    if core.on('islands'):   # the island rule first: it says where the item belongs and how to help there
        r = islands.refuse(aid, k)
        if r: return r
    sg = gwy.subgoals(); mine = lease_of(aid, sg, now)
    if mine == ('sub', k): return f"ok: you already write {k} ({until_text(g, now)})."
    if mine: return (f"not taken: you write {lease_text(*mine)}; one write lease at a time: finish it, or give it back first ("
                     + (f'`net release {mine[1]} "<note>"`' if mine[0] == 'sub' else f'`net drop {mine[1]}`') + ').')
    if writer(g, now): return 'not taken: ' + help_text(k, g, aid, now)
    q = q_order(k); hd = next((x for x in q if q_eligible(x['agent'], now)), None)
    if hd and hd['agent'] != aid:
        return (f"not taken: {k} is free but {len(q)} agent(s) queue for it and it passes in queue order (first: {hd['agent']}); "
                f"`net queue {k}` puts you in line, or pick another item.")
    return None
def with_masks(aid, k, fn):   # an agent about to write k must not see k's verifiers' files: masks first (outside LOCK), fail closed
    from . import checks, readers
    with LOCK: need = bool(readers.verifiers(k, core.now())); W()['pending'][aid] = k
    try:
        if need and not checks.blind_sync(aid):
            with LOCK: W()['pending'].pop(aid, None)
            checks.blind_sync(aid); return None
        return fn()
    finally:
        with LOCK: W()['pending'].pop(aid, None)
        if need:
            try: checks.blind_sync(aid)
            except Exception: pass
def take_sub(aid, k, via):   # `net take <sub>`
    from . import readers
    now = core.now()
    with LOCK:
        gwy.refresh(); g = gwy.sub_get(k, gwy.subgoals()); err = takeable(aid, k, g, now)
        if err: return err
    def go():
        with LOCK:
            r = grant(k, aid, g); now2 = core.now()
            if 'error' in r: log('take_failed', agent=aid, item=k, via=via, err=str(r.get('error'))[:200]); gwy.refresh(); return f"not taken: {r['error']}"
            lease_start(aid, k, now2, via); gwy.refresh(); g2 = gwy.sub_get(k, gwy.subgoals()) or g
            out = [f"ok: you write {k} ({until_text(g2, now2)}; one writer per item: only your deliveries to {k} are judged). `net release {k} "
                   f"\"<note>\"` gives it back with a handoff note; when it ends it passes to {k}'s queue."]
            rd = readers.live(k, now=now2)
            if rd: out.append('readers on it: ' + ', '.join(f"{r['agent']} ({r['role']})" for r in rd))
            P = readers.undecided(k)
            if P: out.append('proposals waiting for your decision: ' + '; '.join(f"#{p['id']} by {p['agent']}: {short(p['text'], 80)}" for p in P))
            cs = readers.cases_live(k)
            if cs: out.append(f"{sum(len(c['files']) for c in cs)} validation case(s) by readers are checked on every delivery (hidden from you).")
            return '\n'.join(out)
    out = with_masks(aid, k, go)
    if out is None:
        with LOCK: log('take_refused', agent=aid, item=k, why='mask')
        return f"not taken: {k} could not be prepared for you (the files of its verifiers could not be hidden from you); retry in a minute."
    return out
def cmd_take(aid, args):   # `net take <sub>` (a write lease) | `net take <ask id>` (an ask's take is its lease)
    from . import asks, readers, staffing
    if args.get('sub') and core.on('leases'): return take_sub(aid, str(args['sub']).strip(), 'take')
    if args.get('sub'): return 'error: `net take` takes an ask id (`net asks` lists them)'
    try: i = int(str(args.get('id') or '0').lstrip('#'))
    except ValueError: return 'error: give an id, e.g. `net take 12`'
    now = core.now()
    with LOCK:
        sg = gwy.subgoals(); asks.tick(now, sg)
        mine = lease_of(aid, sg, now) if core.on('leases') else None
        if mine and mine[0] == 'sub': return f"not taken: you write {mine[1]}; one write lease at a time: finish it, or give it back first (`net release {mine[1]} \"<note>\"`)."
        out = asks.take(aid, i, now, sg)
        if not core.on('leases'): return out
        if re.match(r'error: #\d+ is taken by ', out):   # who writes it, how to help
            rt = readers.roles_text(f'#{i}', {'item': f'#{i}', 'ask': True}, aid, now)
            out = out.rstrip('\n') + ' To help: ' + (rt + '; ' if rt else '') + f'queue for it (`net queue {i}`).'
        if out.startswith('ok: you took'):
            readers.end_all(aid, now, 'took an ask'); q_leave(aid, now, 'took an ask'); staffing.deal_done(aid, now, 'take')
            log('lease_take', agent=aid, item=f"#{i}", via='take')
            from . import ctxmark; ctxmark.on_lease(aid, f"#{i}", now, 'take')
        return out
def cmd_release(aid, args):   # `net release <sub> "<note>"`: the interface's release in aid's name
    from . import files, staffing
    k = str(args.get('sub') or '').strip(); note = str(args.get('note') or '').strip(); now = core.now()
    with LOCK:
        gwy.refresh(); sg = gwy.subgoals(); g = gwy.sub_get(k, sg)
        if not k or g is None: return gwy.unknown_sub(k, sg) if k else 'error: net release <sub> "<handoff note>"'
        if writer(g, now) != aid: return f"error: you do not write {k}" + (f" ({writer(g, now)} does)" if writer(g, now) else '')
    if g.get('lease_netd'):
        with LOCK: W()['nl'].pop(k, None)
        r = {}
        try: gwy.api(aid, {'cmd': 'release', 'item': k, 'note': note}, timeout=120)   # advisory on such interfaces: the note is kept there
        except Exception: pass
    else:
        try: r = gwy.api(aid, {'cmd': 'release', 'item': k, 'note': note}, timeout=120)
        except Exception as e: return f'error: the task interface is unreachable ({type(e).__name__}); retry in a minute'
    if 'error' in r: return f"error: {r['error']}"
    with LOCK:
        mark_rel(k, 'released', now); gwy.refresh(); lease_ended(k, now, 'released'); files.mark_seen(aid, k, note=files.note_key({'handoff_note': note}))
        q = q_order(k)
        return (f"ok: you gave {k} back" + (' with your handoff note' if note else ' (no handoff note: the next writer only gets its file)')
                + (f"; it passes to {q[0]['agent']}, first in its queue." if q else '; it is free for anyone.') + staffing.offer_text(aid, now, skip=k))


# ------------------------------------------------------------- the queue
def q_order(key):   # (LOCK) the order the lease passes in: proposers on that item first, then arrival
    from . import readers
    pa = readers.proposers(key)
    return sorted(W()['q'].get(key) or [], key=lambda x: (0 if x['agent'] in pa else 1, x['t']))
def q_eligible(x, now): return core.is_online(x) and not lease_of(x, gwy.subgoals(), now) and x not in W()['pending']
def queued_at(aid): return next((k for k, L in W()['q'].items() if any(x['agent'] == aid for x in L)), None)
def queued_total(): return sum(len(v) for v in W()['q'].values())
def q_leave(aid, now, why):   # (LOCK)
    for k, L in list(W()['q'].items()):
        if any(x['agent'] == aid for x in L):
            W()['q'][k] = [x for x in L if x['agent'] != aid]; log('queue', agent=aid, item=k, op='leave', why=why)
            if not W()['q'][k]: W()['q'].pop(k, None)
def cmd_queue(aid, args):
    from . import asks, readers, staffing
    raw = str(args.get('item') or '').strip(); now = core.now()
    with LOCK:
        sg = gwy.subgoals()
        if args.get('leave'):
            k = queued_at(aid)
            if not k: return 'ok: you are in no queue.'
            q_leave(aid, now, 'left'); return f"ok: you left {name(k)}'s queue."
        if not raw: return 'error: net queue <item> (a sub-goal, or an ask as #N) | net queue --leave'
        if raw.lstrip('#').isdigit():
            i = int(raw.lstrip('#')); m = asks.mem(i)
            if not asks.live(m): return f'error: #{i} is not a live ask'
            key, wr, u = f'#{i}', m.get('taker'), (m.get('lease_t') or now) + asks.lease_s()
            if not wr: return f"error: ask #{i} is open: take it (`net take {i}`)"
        else:
            g = gwy.sub_get(raw, sg)
            if g is None: return gwy.unknown_sub(raw, sg)
            key, wr = raw, writer(g, now); u = until(g, now) if wr else None
            if core.on('islands'):
                from . import islands
                r = islands.refuse(aid, raw)
                if r: return r
            if not wr: return f"error: {raw} has no writer: take it (`net take {raw}`)"
        if wr == aid: return f'error: you write {name(key)}'
        mine = lease_of(aid, sg, now)
        if mine: return f"error: you write {lease_text(*mine)}: finish it or give it back before you queue for another item"
        prev = queued_at(aid)
        if prev == key: return f"ok: you are already #{[x['agent'] for x in q_order(key)].index(aid) + 1} in {name(key)}'s queue."
        if prev: q_leave(aid, now, 'requeue ' + key)
        W()['q'].setdefault(key, []).append({'agent': aid, 't': now}); staffing.deal_done(aid, now, 'queue')
        order = [x['agent'] for x in q_order(key)]; pos = order.index(aid) + 1
        log('queue', agent=aid, item=key, op='join', pos=pos, n=len(order), writer=wr)
        h = '' if key.startswith('#') else readers.roles_text(key, gwy.sub_get(key, sg), aid, now)
        return (f"ok: you are #{pos} in {name(key)}'s queue (written by {wr} until {hhmm(u)}); when its lease ends it passes to the first "
                f"in line who writes nothing, proposers first." + (f" Left {name(prev)}'s queue (one place at a time)." if prev else '')
                + (f" While you wait, help on it: {h}." if h else ''))


# ------------------------------------------------------------- who writes it and how to help
def help_text(k, g, aid, now):   # (LOCK)
    from . import asks, readers, splits
    wr = writer(g, now); u = until(g, now); opts = []
    rt = readers.roles_text(k, g, aid, now)
    if rt: opts.append(rt)
    parts = [m for m in asks.live_asks() if m['status'] == 'open' and m.get('split_item') == k]
    if parts: opts.append('take a part (' + ', '.join(f"#{m['id']} {short(m['text'], 40)}" for m in parts[:3]) + ': `net take <id>`)')
    q = q_order(k)
    opts.append(f"queue for it (`net queue {k}`" + (f"; {len(q)} waiting" if q else '') + '; the lease passes in queue order when it ends, proposers first)')
    if core.on('splits') and not splits.proposed(k): opts.append(f"propose a split (`net split {k} --file <plan>`)")
    lease = (f"until {hhmm(u)} ({in_min(u, now)}; renewed by its judged deliveries)" if lease_gw(g) else f"(its claim lapses after {int(core.C['pilot_idle_s'] / 60)} min without an action)")
    return f"{k} is written by {wr} {lease}; only its writer delivers to it. To help: " + '; '.join(opts) + '.'


# ------------------------------------------------------------- the pass-through: claims checked, refusals worded, leases and deliveries observed
NEEDS = ('claim', 'submit', 'release', 'note', 'act', 'reset')
class Hook:
    @staticmethod
    def pre(rq):
        if not rq.agent or rq.cmd not in NEEDS: return None
        k = gwy.base(rq.item) if rq.cmd in ('act', 'reset', 'claim', 'release') else rq.item
        if not k: return None
        rq.state['lease_k'] = k; now = core.now()
        with LOCK:
            g = gwy.sub_get(k, gwy.subgoals())
            if g is None: return None
            if g.get('lease_netd') and rq.cmd == 'submit':   # the netd keeps this lease: a non-writer's delivery is refused here, untimed
                wr = writer(g, now)
                if wr == rq.agent: W()['nl'][k]['infl'] += 1; rq.state['infl'] = True; return None
                log('refusal', agent=rq.agent, item=k, cmd='submit', why='held' if wr else 'no lease', writer=wr)
                return {'error': ('not accepted: ' + help_text(k, g, rq.agent, now) + ' Your code was not timed.') if wr else
                        f"you do not hold {k} — {k} is free now: `net take {k}` (or the task tool's claim) makes it your write lease. Your code was not timed."}
            if rq.cmd != 'claim': return None
            mine = lease_of(rq.agent, gwy.subgoals(), now)
            if mine and mine != ('sub', k):
                log('refusal', agent=rq.agent, item=k, cmd='claim', why='one lease', holds=lease_text(*mine))
                return {'error': f"not taken: you write {lease_text(*mine)}; one write lease at a time: finish it, or give it back first ("
                                 + (f'`net release {mine[1]} "<note>"`' if mine[0] == 'sub' else f'`net drop {mine[1]}`') + ').'}
            err = None if mine == ('sub', k) else takeable(rq.agent, k, g, now)
            if err and not err.startswith('ok:'):
                log('refusal', agent=rq.agent, item=k, cmd='claim', why='queue' if 'in queue order' in err else 'island' if 'belongs to island' in err else 'held', writer=writer(g, now))
                return {'error': err[len('not taken: '):] if err.startswith('not taken: ') else err, 'writer': writer(g, now)}
            if g.get('lease_netd') and mine != ('sub', k): grant(k, rq.agent, g)
        from . import checks, readers
        with LOCK:
            need = bool(readers.verifiers(k, now))
            if need: W()['pending'][rq.agent] = k
        if need:
            rq.state['masked'] = True
            if not checks.blind_sync(rq.agent):
                with LOCK: W()['pending'].pop(rq.agent, None)
                checks.blind_sync(rq.agent)
                return {'error': f"{k} could not be prepared for you (the files of its verifiers could not be hidden from you); retry in a minute."}
        return None
    @staticmethod
    def post(rq, code, data):
        k = rq.state.get('lease_k')
        if not k: return data
        with LOCK:
            if rq.state.get('masked'): W()['pending'].pop(rq.agent, None)
            return on_reply(rq.agent, k, rq.cmd, code, data, core.now(), rq.state) if code == 200 else data
    @staticmethod
    def done(rq):
        from . import checks
        if rq.state.get('masked'): checks.blind_sync(rq.agent)
def on_reply(ag, k, cmd, code, data, now, st_):   # (LOCK) after the task interface answered
    from . import readers, staffing
    try: rep = json.loads(data)
    except Exception: return data
    if not isinstance(rep, dict): return data
    st = W(); g = gwy.sub_get(k, gwy.subgoals())
    if st_.get('infl') and st['nl'].get(k): st['nl'][k]['infl'] = max(0, st['nl'][k]['infl'] - 1)
    if 'error' in rep:
        e = str(rep['error'])
        if cmd in NEEDS and g is not None and re.search(r'is held by|do not hold|not the pilot|is piloted by', e):   # the interfaces' wordings of 'held by another'
            gwy.refresh(); gg = gwy.sub_get(k, gwy.subgoals()) or g
            wr = writer(gg, now) or rep.get('writer')
            if wr and wr != ag:
                rep['error'] = ('not accepted: ' if cmd == 'submit' else '') + help_text(k, dict(gg, holder=wr), ag, now) + (' Your code was not timed.' if cmd == 'submit' else '')
                log('refusal', agent=ag, item=k, cmd=cmd, why='held', writer=wr); return json.dumps(rep).encode()
            if not wr and cmd != 'claim':
                rep['error'] = e + f" — {k} is free now: `net take {k}` (or the task tool's claim) makes it your write lease."
                log('refusal', agent=ag, item=k, cmd=cmd, why='no lease', writer=None); return json.dumps(rep).encode()
        return data
    if cmd == 'claim': st['act'][(ag, k)] = now; lease_start(ag, k, now, 'claim'); gwy.refresh()
    elif cmd in ('act', 'reset'): st['act'][(ag, k)] = now
    elif cmd == 'release':
        if (g or {}).get('lease_netd') and (st['nl'].get(k) or {}).get('agent') == ag: st['nl'].pop(k, None)
        mark_rel(k, 'released', now); lease_ended(k, now, 'released'); gwy.refresh()
    elif cmd == 'submit' and ('correct' in rep or 'valid' in rep) and not rep.get('infra'):
        st['act'][(ag, k)] = now; cur = st['wr'].get(k)
        if cur and cur['agent'] == ag:
            cur['n'] += 1; lv0 = cur.get('lv'); lv = gwy.inbound(rep).get('progress')
            prog = bool(rep.get('correct')) and isinstance(lv, int) and (lv0 is None or lv > lv0)
            if isinstance(lv, int): cur['lv'] = max(lv0 or 0, lv)
            if prog:
                cur['acc'] += 1; cur['noacc'] = 0; st.setdefault('prog', {})[k] = now
                for x in {r['agent'] for r in readers.live(k, now=now)} | {x['agent'] for x in st['q'].get(k, [])}:
                    core.news(x, f"{k} PROGRESSED: {ag} delivered an accepted version ({short(rep.get('why'), 90)}); reader work on it is open again.")
            else: cur['noacc'] = cur.get('noacc', 0) + 1
            nl = st['nl'].get(k)
            if nl and nl['agent'] == ag:   # the netd's own lease: renewed like the interface's (cap on deliveries without an accepted one)
                nl['noacc'] = 0 if prog else nl['noacc'] + 1
                if nl['noacc'] <= core.C['lease_cap']: nl['until'] = max(nl['until'], now + L_s())
        staffing.deal_done(ag, now, 'delivery')
    return data


# ------------------------------------------------------------- the loop: leases ended or started unseen, dormant writers, queues and handovers
def tick(now):   # (LOCK) -> handovers to make outside LOCK [(sub, agent)]
    from . import asks
    st = W(); sg = gwy.subgoals(); todo = []
    if not sg: return todo
    for k, r in list(st['nl'].items()):   # the netd's own leases that ran out
        if r['until'] <= now and r['infl'] <= 0: st['nl'].pop(k, None)
    if core.C.get('handover') == 'queue' and queue_handover(now, sg): gwy.refresh(); sg = gwy.subgoals()
    if st['nl'] or any(gwy.nx(g) for g in sg): sg = gwy.subgoals()
    cur = {g['item']: writer(g, now) for g in sg}
    for k, rec in list(st['wr'].items()):
        if cur.get(k) != rec['agent']: lease_ended(k, now)
    for k, wr in cur.items():
        if wr and k not in st['wr']: lease_start(wr, k, now, 'seen')
    for k, wr in cur.items():   # a dormant writer's lease ends
        a = core.S['agents'].get(wr) if wr else None
        if a and a.get('sleeping'):
            r = end_lease(k, wr, gwy.sub_get(k, sg), '')
            if 'error' not in r: mark_rel(k, 'asleep', now); lease_ended(k, now, 'asleep'); cur[k] = None; gwy.refresh()
    for key, L in list(st['q'].items()):   # dormant agents and finished items leave; a free item passes to the first eligible
        L2 = [x for x in L if core.is_online(x['agent'])]
        if len(L2) != len(L): st['q'][key] = L2
        if key.startswith('#'):
            m = asks.mem(int(key[1:]))
            if not asks.live(m): st['q'].pop(key, None); continue
            if m['status'] == 'open':
                hd = next((x for x in q_order(key) if q_eligible(x['agent'], now)), None)
                if hd:
                    from . import readers
                    m['status'], m['taker'], m['lease_t'] = 'taken', hd['agent'], now; m.setdefault('takes', []).append((hd['agent'], now))
                    q_leave(hd['agent'], now, 'handover'); readers.end_all(hd['agent'], now, 'handover')
                    log('handover', item=key, agent=hd['agent'], waited_s=round(now - hd['t'], 1), kind='ask')
                    from . import ctxmark; ctxmark.on_lease(hd['agent'], key, now, 'handover')
                    core.news(hd['agent'], f"HANDOVER: ask #{m['id']} passed to you from its queue: you write it now (lease {int(asks.lease_s() / 60)} min, `net take {m['id']}` renews): "
                                           f"{core.short(m['text'], 150)} — done: {core.cut(m['done'], 100)}; deliver with --resolves {m['id']}.")
            continue
        g = gwy.sub_get(key, sg)
        if g is None or g.get('state') in gwy.DONE or gwy.sub_value(g) <= 0 or not st['q'].get(key): st['q'].pop(key, None); continue
        if cur.get(key) is None:
            hd = next((x for x in q_order(key) if q_eligible(x['agent'], now)), None)
            if hd: todo.append((key, hd['agent']))
    return todo
def queue_handover(now, sg):   # (LOCK) handover='queue' (net12): a sub-goal lease whose writer has spent queue_handover_s of effort on it since its
    from . import effort, files   # last progress passes to the first eligible agent in its queue (the existing handover); nobody queued: it stays
    done = False
    for g in sg:
        k = g['item']; wr = writer(g, now)
        if not wr or g.get('state') in gwy.DONE: continue
        E = effort.own(k, wr, now)
        if E < core.C['queue_handover_s']: continue
        hd = next((x for x in q_order(k) if x['agent'] != wr and q_eligible(x['agent'], now)), None)
        if not hd: continue
        d = files.dossier(k)
        note = (f"passed to its queue after {E / 60:.0f} min of {wr}'s effort without progress" + (f" — {wr}'s file v{d['v']}: {short(d['text'], 140)}" if d and d['author'] == wr else ''))
        r = end_lease(k, wr, g, note)
        if 'error' in r: log('handover_failed', item=k, agent=hd['agent'], why='end', err=str(r.get('error'))[:200]); continue
        mark_rel(k, 'queue', now); lease_ended(k, now, 'queue'); done = True
        log('queue_handover', item=k, agent=wr, to=hd['agent'], effort_min=round(E / 60, 1), queued=len(q_order(k)))
        core.news(wr, f"YOUR LEASE ON {k} PASSED TO {hd['agent']} (first in its queue) at {hhmm(now)}: {E / 60:.0f} min of your effort without progress, "
                      f"and somebody was waiting. Its file and your note go with it; rewrite the file now if you learned something (`net file {k} --set \"...\"`).")
    return done
def handover(k, ag):   # (outside LOCK) masks for the item's verifiers, then the lease to ag
    from . import readers
    now = core.now()
    with LOCK:
        g = gwy.sub_get(k, gwy.subgoals())
        if g is None or writer(g, now) or not q_eligible(ag, now): return
    def go():
        with LOCK:
            r = grant(k, ag, g); now2 = core.now()
            if 'error' in r:
                log('handover_failed', item=k, agent=ag, err=str(r.get('error'))[:200]); gwy.refresh()
                if r.get('holds'): q_leave(ag, now2, 'holds ' + str(r['holds']))
                return True
            q = q_order(k); x = next((y for y in q if y['agent'] == ag), None); prop = ag in readers.proposers(k)
            lease_start(ag, k, now2, 'handover'); gwy.refresh(); g2 = gwy.sub_get(k, gwy.subgoals()) or g
            log('handover', item=k, agent=ag, waited_s=round(now2 - x['t'], 1) if x else None, proposer=prop, kind='sub')
            core.news(ag, f"HANDOVER: {k} passed to you from its queue" + (' (proposers first)' if prop else '') + f": you write it now ({until_text(g2, now2)}). "
                          "Its file and the last writer's note come with it (SUB-GOAL FILE in your view).")
            for y in q:
                if y['agent'] != ag: core.news(y['agent'], f"{k} passed to {ag}; you stay in its queue.")
            return True
    if with_masks(ag, k, go) is None:
        with LOCK: log('handover_failed', item=k, agent=ag, why='mask')
def loop():
    from . import readers, splits, staffing
    with LOCK:
        now = core.now(); todo = tick(now); sg = gwy.subgoals()
        rtodo = readers.tick(now) if core.on('readers') else []
        due = splits.tick(now, sg) if core.on('splits') else []
        if sg: staffing.staff_event(sg, now)
    for k, ag in todo: handover(k, ag)
    for c in rtodo: readers.cases_start(c)
    for sp in due: splits.effect(sp, sp['by'], core.now(), 'timeout')


# ------------------------------------------------------------- views
def item_lines(k, g, now, aid=None):   # (LOCK) the item's readers, queue, proposals, cases and parts
    from . import readers, splits
    L = []; rd = readers.live(k, now=now)
    if rd: L.append('  readers: ' + ', '.join(f"{'you' if r['agent'] == aid else r['agent']} ({r['role']}, until {hhmm(r['lease_t'] + core.C['role_lease_s'])})" for r in rd))
    q = q_order(k)
    if q: L.append('  queue: ' + ', '.join(x['agent'] for x in q))
    P = readers.undecided(k)
    if P: L.append('  proposals (decide: `net propose ' + k + ' --use <id>` / `--decline <id> "<why>"`): ' + '; '.join(f"#{p['id']} by {p['agent']}: {short(p['text'], 70)} [{', '.join(p['files'])}]" for p in P[:3]))
    cs = readers.cases_live(k)
    if cs: L.append(f"  validation cases by readers: {sum(len(c['files']) for c in cs)} in {len(cs)} set(s) ({', '.join('c' + str(c['id']) + ' by ' + c['agent'] for c in cs)}): every delivery is checked against them; hidden from the writer")
    return L + (splits.item_lines(k) if core.on('splits') else [])
def block_lines(aid, g, now): return item_lines(g['item'], g, now, aid) if core.on('leases') else []
def sub_row(g, now, aid):   # (LOCK) one SUB-GOALS row
    from . import files, readers, staffing
    from . import alloc
    k = g['item']; wr = writer(g, now); d = files.dossier(k)
    s = f"{k} v={alloc.value('sub', k, g, None, now):.2f} ({alloc.why('sub', k, g, now)})" if alloc.on() else f"{k} v={gwy.sub_value(g):.2f}"   # net12: share x value x p
    if wr:
        s += f" · written by {'you' if wr == aid else wr}" + (f" until {hhmm(until(g, now))}" if lease_gw(g) else '')
        rd = readers.live(k, now=now)
        if rd: s += ' · readers: ' + ', '.join(f"{r['agent']} {r['role']}" for r in rd)
        if len(rd) < core.C['reader_cap']:
            ro = readers.open_roles(k, g, now)
            if ro: s += ' · open: ' + ', '.join(ro)
        q = W()['q'].get(k) or []
        if q: s += f" · queue {len(q)}"
    else: s += ' · FREE'
    s += f" · [{','.join(g.get('tags') or [])}] {gwy.wk('progress')} {g.get('progress')}/{g.get('progress_max') or '?'}" + (f" · file v{d['v']}" if d else '')   # the progress under the interface's name
    s += ' · STALLED, RETRY SLOT OPEN' if staffing.stalled(k) and not wr else ''
    if g.get('cases'): s += f" · {g['cases']} cases"
    return '  ' + short(s, 138)
