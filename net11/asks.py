"""Asks (求助单): a piece of work another agent can do, on a sub-goal, with value conservation (value = V(sub) x the shares along the
chain; a child's share <= its parent's remaining share), caps, priority, a 20-min take lease (one taken ask per agent), a 60-min expiry
when untaken, resolve / close / obsolete / metoo, a public folder (--dir), and refutation with a reason (no --attempt): the ask and its
live children become obsolete. A part of a split is an ask."""
import math
from . import core, embed, gateway as gwy
from .core import LOCK, log, cut, one_line, ago, ids_of, put_extra

FLOOR, AUTHOR_CAP, SUB_CAP, TASK_MAX, DONE_MAX, WHY_MAX, CLOSE_MAX, N_ASKS = 0.05, 2, 6, 150, 100, 80, 150, 3
LIVE = ('open', 'taken')


def init():
    from . import info
    core.command('ask')(cmd_ask); core.command('asks')(cmd_asks); core.command('drop')(cmd_drop)
    core.command('metoo')(cmd_metoo); core.command('close')(cmd_close)
    info.REFUTERS.append(lambda t, sg: ('ask', int(t)) if t.isdigit() and is_ask(info.mem(int(t))) else None)
    info.TARGETS['ask'] = Refute


def lease_s(): return core.C['ask_lease_s']
def expire_s(): return core.C['ask_expire_s']
def mem(i): from .info import mem as m; return m(i)
def is_ask(m): return bool(m) and m.get('type') == 'ask'
def live(m): return is_ask(m) and m['status'] in LIVE
def live_asks(): return [m for m in core.S['mems'] if live(m)]
def chain(m):   # the ask and its ancestors, root first
    out = [m]
    while out[0].get('parent'):
        p = mem(out[0]['parent'])
        if p is None or p in out: break
        out.insert(0, p)
    return out
def value(m, sg=None):
    v = gwy.sub_value(gwy.sub_get(m['sub'], sg))
    for x in chain(m): v *= x['share']
    return v
def path(m, sg=None): return f"{m['sub']} (v={gwy.sub_value(gwy.sub_get(m['sub'], sg)):.2f}) > " + ' > '.join(f"#{x['id']}" for x in chain(m))
def takers(m): return 1 if m['status'] == 'taken' and m.get('taker') else 0
def priority(m, now, sg=None):   # value x (2 if blocking or the sub-goal is STALLED) x (1 + metoo) x age factor / (1 + takers)
    from . import staffing
    age = max(0.0, now - m['open_t']) / 60
    return (value(m, sg) * (2 if (m.get('blocking') or staffing.stalled(m['sub'])) else 1) * (1 + len(m['metoo'])) * min(3.0, 1 + age / 15) / (1 + takers(m)))
def children(m): return [c for c in core.S['mems'] if is_ask(c) and c.get('parent') == m['id']]
def remaining_share(p): return 1.0 - sum(c['share'] for c in children(p) if live(c))
def held(aid): return next((m for m in live_asks() if m['status'] == 'taken' and m.get('taker') == aid), None)
def work_asks(now, sg=None): return [m for m in live_asks() if value(m, sg) >= FLOOR]
def notice(aid, text, kind, ask):   # a one-time line in aid's ANSWERS
    if aid and '@' not in aid: core.agent(aid).setdefault('notices', []).append({'t': core.now(), 'text': text, 'kind': kind, 'ask': ask, 'shown': False})
def close(m, status, now, why, by=None, ev=None, **kw):   # -> the taker it had; live children become obsolete (recursively)
    tk = m.get('taker'); m['status'], m['closed_t'], m['close_why'], m['taker'] = status, now, why, None
    if ev: log(ev, ask=m['id'], agent=by, author=m['author'], sub=m['sub'], taker=tk, why=why, **kw)
    for c in children(m):
        if live(c):
            ctk = close(c, 'obsolete', now, f"its parent #{m['id']} was {status}", ev='ask_obsolete', reason='parent', parent=m['id'])
            for x in {c['author'], ctk} - {None}: notice(x, f"OBSOLETE #{c['id']} — its parent #{m['id']} was {status}", 'obsolete', c['id'])
    return tk
def reopen(m, now): m['status'], m['taker'], m['open_t'] = 'open', None, now
def tick(now, sg=None):   # leases, the expiry, obsolete on a finished sub-goal
    sg = gwy.subgoals() if sg is None else sg
    for m in live_asks():
        if not live(m): continue
        g = gwy.sub_get(m['sub'], sg)
        if g is not None and gwy.sub_done(g):
            tk = close(m, 'obsolete', now, f"sub-goal {m['sub']} is done", ev='ask_obsolete', reason='subgoal')
            for x in {m['author'], tk} - {None}: notice(x, f"OBSOLETE #{m['id']} — sub-goal {m['sub']} is done", 'obsolete', m['id'])
        elif m['status'] == 'taken' and now - m['lease_t'] >= lease_s():
            tk = m['taker']; reopen(m, now); log('lease_expired', ask=m['id'], agent=tk, sub=m['sub'])
        elif m['status'] == 'open' and now - m['open_t'] >= expire_s():
            close(m, 'expired', now, f'nobody took it within {int(expire_s() / 60)} min', by=m['author'], ev='ask_expired')
            notice(m['author'], f"EXPIRED #{m['id']} — ask again if still needed", 'expired', m['id'])
def for_agent(aid, now, sg, floor=False, skip_subs=()):   # open asks for aid: priority x (0.5 + 0.5 cos(position, ask)), not its own
    from . import semantic
    p = semantic.pos(core.agent(aid))
    c = [m for m in live_asks() if m['status'] == 'open' and m['author'] != aid and m['sub'] not in skip_subs and (not floor or value(m, sg) >= FLOOR)]
    return sorted(c, key=lambda m: (-(priority(m, now, sg) * (0.5 + 0.5 * embed.cos(p, m['emb']))), m['id']))
def line(m, now, sg, aid=None, status=False):
    from .info import summ
    s = (f"#{m['id']} p={priority(m, now, sg):.2f} v={value(m, sg):.2f} {path(m, sg)} · {summ(m)} — done: {cut(m['done'], DONE_MAX)}"
         + (' [blocking]' if m.get('blocking') else '') + (f" [{len(m['metoo'])} metoo]" if m['metoo'] else '') + (f" [{len(m['files'])} files]" if m['files'] else ''))
    if status: s += (f" [taken by {'you' if m['taker'] == aid else m['taker']}]" if m['status'] == 'taken' else '') + (' [yours]' if m['author'] == aid else '')
    return s + (f" [material: {m['dir']}]" if m.get('dir') else '')
def state_text(m, now):
    st = m['status']
    if st == 'open': return f"OPEN, expires in {max(0, int((expire_s() - (now - m['open_t'])) / 60))}m"
    if st == 'taken': return f"TAKEN by {m['taker']} (lease {max(0, int((lease_s() - (now - m['lease_t'])) / 60))}m left)"
    if st == 'resolved': return f"RESOLVED by #{m.get('resolved_by')}"
    return f"{st.upper()}: {cut(m.get('close_why') or '', CLOSE_MAX)}".rstrip(': ')
def show(m, now, full):
    sh = (lambda s, cap: str(s or '')) if full else cut
    sg = gwy.subgoals(); tick(now, sg); ch = children(m); i = m['id']
    from .info import files_text
    out = [f"#{i} ask {state_text(m, now)} by {m['author']} {ago(m['t'], now)} | {path(m, sg)} | share {m['share']:.2f} | value {value(m, sg):.2f}"
           f" | priority {priority(m, now, sg):.2f}" + (' | blocking' if m.get('blocking') else '') + (f" | {len(m['metoo'])} metoo" if m['metoo'] else ''),
           f"task: {sh(m['text'], TASK_MAX)}", f"done: {sh(m['done'], DONE_MAX)}"]
    if m.get('why'): out.append(f"why: {sh(m['why'], WHY_MAX)}")
    if ch: out.append('children: ' + ', '.join(f"#{c['id']} (share {c['share']:.2f}, {c['status']})" for c in ch) + (f"; remaining share {remaining_share(m):.2f}" if live(m) else ''))
    if m['files']: out.append('files: ' + files_text(m))
    return '\n'.join(out)


# ------------------------------------------------------------- commands
def cmd_ask(aid, args):
    from . import info, pub, semantic
    task, done, why = one_line(args.get('task')), one_line(args.get('done')), one_line(args.get('why'))
    if not task: return 'error: empty task: net ask "<task>" --done "<deliverable + how to check it>"'
    if not done: return 'error: an ask needs --done "<deliverable + how to check it>" (what to deliver and how to accept it)'
    par, share, blocking, now = ids_of(args.get('parent')), args.get('share'), bool(args.get('blocking')), core.now()
    d, err = pub.check_dir(args.get('dir'))
    if err: return err
    def checks(sg):   # -> (sub, parent ask, share, None) or an error
        if par:
            p = mem(par[0])
            if not is_ask(p): return None, None, None, f'error: #{par[0]} is not an ask'
            if not live(p): return None, None, None, f"error: the parent ask #{p['id']} is {p['status']}; a child needs a live (open or taken) parent"
            rem = remaining_share(p)
            try: f = float(share)
            except (TypeError, ValueError): return None, None, None, (f"error: a child ask needs --share F with 0 < F <= {rem:.2f} (the parent #{p['id']}'s "
                                                                     'remaining share: 1 minus the shares of its live children)')
            if not (0 < f <= rem + 1e-9) or not math.isfinite(f):
                return None, None, None, (f"not posted: --share {share} is not possible: the parent #{p['id']} has {rem:.2f} of its share left "
                                          f'(1 minus the shares of its live children); give 0 < F <= {rem:.2f}')
            sub = p['sub']
        else:
            p, sub = None, (args.get('sub') or '').strip() or None
            if not sub: ps = gwy.piloted(aid, sg); sub = ps[0] if ps else None
            if not sub: return None, None, None, 'error: an ask must belong to a sub-goal: give --sub <id> (or ask while you pilot one)'
            g = gwy.sub_get(sub, sg)
            if g is None: return None, None, None, gwy.unknown_sub(sub, sg)
            if gwy.sub_done(g): return None, None, None, f'error: sub-goal {sub} is done; it needs no ask'
            try: f = 1.0 if share in (None, '') else float(share)
            except (TypeError, ValueError): return None, None, None, 'error: --share must be a number, 0 < F <= 1'
            if not (0 < f <= 1) or not math.isfinite(f): return None, None, None, 'error: a root ask has share 1.0 (default); --share must be 0 < F <= 1'
        mine = [m for m in live_asks() if m['author'] == aid]
        if len(mine) >= AUTHOR_CAP:
            return None, None, None, (f"not posted: you already have {len(mine)} live asks (cap {AUTHOR_CAP}): " + '; '.join(f"#{m['id']} {m['status']}: {info.summ(m)}" for m in mine)
                                      + '. Close one (`net close <id> "<why>"`) or wait until one is resolved.')
        onsub = [m for m in live_asks() if m['sub'] == sub]
        if len(onsub) >= SUB_CAP:
            return None, None, None, f'not posted: sub-goal {sub} already has {len(onsub)} live asks (cap {SUB_CAP}). `net asks` lists them: `net metoo <id>` one you need too, or take one.'
        return sub, p, f, None
    with LOCK:
        sg = gwy.subgoals(); tick(now, sg); sub, p, f, err = checks(sg)
        if err: return err
        files, err = info.check_files(args.get('files') or [])
        if err: return err
    e = embed.one(' — '.join(x for x in (task, done, why) if x))
    with LOCK:
        sg = gwy.subgoals(); sub, p, f, err = checks(sg)   # again: another agent may have posted meanwhile
        if err: return err
        m = info.add_mem(aid, 'ask', task, now, e, done=done, why=why, sub=sub, parent=p['id'] if p else None, share=f, blocking=blocking,
                         status='open', taker=None, lease_t=None, open_t=now, metoo=[])
        note = info.overlong(aid, 'ask', [('task', task, TASK_MAX), ('done', done, DONE_MAX), ('why', why, WHY_MAX)], ref=f"net show {m['id']} --full")
        m['over'] = {k: len(t) for k, t, cap in (('task', task, TASK_MAX), ('done', done, DONE_MAX), ('why', why, WHY_MAX)) if len(t) > cap}
        if files: m['files'] = info.store_files(m['id'], files)
        semantic.touch(core.agent(aid), e)
        v = value(m, sg)
        log('ask', agent=aid, id=m['id'], sub=sub, parent=m['parent'], share=f, value=round(v, 4), v_sub=round(gwy.sub_value(gwy.sub_get(sub, sg)), 4),
            depth=len(chain(m)), blocking=blocking, task=task, done=done, why=why, files=[x['name'] for x in m['files']], over=sorted(m['over']))
        out = (f"ok: ask #{m['id']} posted on {path(m, sg)} (value {v:.2f}, priority {priority(m, now, sg):.2f}"
               + (', below the floor: listed, but it does not count as work' if v < FLOOR else '') + f"). Other agents see it in ASKS; the pilot of "
               f"{sub} sees it in its SUB-GOAL FILE. It expires if nobody takes it within {int(expire_s() / 60)} min. A finding with --resolves "
               f"{m['id']} answers it (you see it under ANSWERS); `net close {m['id']} \"<why>\"` withdraws it." + ('\n' + note if note else ''))
        if d: m['dir'] = d; log('ask_dir', agent=aid, id=m['id'], dir=d); out = put_extra(out, f'Its material: {d} (the taker sees the folder).')
        return out
def cmd_asks(aid, args):
    from .info import summ
    now = core.now()
    with LOCK:
        sg = gwy.subgoals(); tick(now, sg); allm = bool(args.get('all'))
        lv = sorted(live_asks(), key=lambda m: -priority(m, now, sg))
        out = [f"#{m['id']} {state_text(m, now)} · " + line(m, now, sg).split(' ', 1)[1] + f" · by {m['author']} {ago(m['t'], now)}" for m in lv]
        if allm:
            cl = [m for m in core.S['mems'] if is_ask(m) and not live(m)]
            if cl: out += ['closed:'] + [f"#{m['id']} {state_text(m, now)} · {path(m, sg)} · {summ(m)} — done: {cut(m['done'], DONE_MAX)} · by {m['author']} {ago(m['t'], now)}" for m in cl]
        log('asks', agent=aid, all=allm, live=[m['id'] for m in lv])
        return '\n'.join(out) or '(no live asks; `net asks --all` also lists closed ones)'
def _get(args, cmd):
    try: return int(str(args.get('id') or '0').lstrip('#')), None
    except ValueError: return None, f'error: give an id, e.g. `net {cmd} 12`'
def take(aid, i, now, sg):   # (LOCK) take or renew ask i -> reply text
    from .info import summ, files_text
    m = mem(i)
    if not is_ask(m): return f'error: #{i} is not an ask (`net asks` lists them)'
    if m['author'] == aid: return f'error: you cannot take your own ask; answer it yourself with --resolves {i}, or withdraw it with `net close {i} "<why>"`'
    if m['status'] == 'taken' and m['taker'] == aid:
        m['lease_t'] = now; log('take', agent=aid, ask=i, renew=True, sub=m['sub']); return f'ok: your lease on #{i} is renewed: {int(lease_s() / 60)} min.'
    if m['status'] == 'taken': return f"error: #{i} is taken by {m['taker']} (lease {max(0, int((lease_s() - (now - m['lease_t'])) / 60))}m left); pick another (`net asks`)"
    if m['status'] != 'open': return f"error: #{i} is {state_text(m, now)}; there is nothing to take"
    h = held(aid)
    if h: return f"error: you already hold #{h['id']} (one taken ask at a time): answer it (--resolves {h['id']}) or `net drop {h['id']}` first"
    set_taken(aid, m, now, sg)
    return (f"ok: you took #{i} for {int(lease_s() / 60)} min (`net take {i}` renews). Do it, then answer with `net post finding \"<result>\" "
            f"--resolves {i}` (--attach files if useful); `net drop {i}` returns it if you stop.\ntask: {summ(m)}\ndone: {cut(m['done'], DONE_MAX)}"
            + (f"\nwhy: {cut(m['why'], WHY_MAX)}" if m.get('why') else '') + (f"\nmaterials: {files_text(m)}" if m['files'] else '') + f"\npath: {path(m, sg)}"
            + (f"\nmaterial folder: {m['dir']}" if m.get('dir') else ''))
def set_taken(aid, m, now, sg, **kw):   # (LOCK) aid takes open ask m
    from . import semantic
    m['status'], m['taker'], m['lease_t'] = 'taken', aid, now; m.setdefault('takes', []).append((aid, now))
    semantic.add_edge(aid, m['author'], now); semantic.touch(core.agent(aid), m['emb'])
    log('take', agent=aid, ask=m['id'], renew=False, sub=m['sub'], author=m['author'], waited_s=round(now - m['open_t']), since_post_s=round(now - m['t']),
        value=round(value(m, sg), 4), suggested=False, **kw)
def cmd_drop(aid, args):
    i, err = _get(args, 'drop')
    if err: return err
    with LOCK:
        now = core.now(); tick(now); m = mem(i)
        if not is_ask(m): return f'error: #{i} is not an ask (`net asks` lists them)'
        if m['status'] != 'taken' or m['taker'] != aid: return f'error: you do not hold #{i}'
        reopen(m, now); log('drop', agent=aid, ask=i, why='drop')
        return f'ok: #{i} is open again (its {int(expire_s() / 60)}-min expiry starts again).'
def cmd_metoo(aid, args):
    i, err = _get(args, 'metoo')
    if err: return err
    with LOCK:
        now = core.now(); tick(now); m = mem(i)
        if not is_ask(m): return f'error: #{i} is not an ask (`net asks` lists them)'
        if m['author'] == aid: return f'error: #{i} is your own ask'
        if not live(m): return f"error: #{i} is {state_text(m, now)}"
        if aid in m['metoo']: return f'error: you already support #{i}'
        m['metoo'].append(aid); log('metoo', agent=aid, ask=i, n=len(m['metoo']))
        return f"ok: #{i} now has {len(m['metoo'])} metoo (its priority rises)."
def cmd_close(aid, args):
    from .info import overlong
    i, err = _get(args, 'close')
    if err: return err
    with LOCK:
        now = core.now(); tick(now); m = mem(i)
        if not is_ask(m): return f'error: #{i} is not an ask (`net asks` lists them)'
        why = one_line(args.get('why'))
        if m['author'] != aid: return f"error: only its author ({m['author']}) can withdraw #{i}"
        if not live(m): return f"error: #{i} is {state_text(m, now)}"
        if not why: return f'error: say why: net close {i} "<why>"'
        note = overlong(aid, 'close', [('close why', why, CLOSE_MAX)])
        ch = [c['id'] for c in children(m) if live(c)]
        tk = close(m, 'closed', now, why, by=aid, ev='ask_closed', over=len(why) > CLOSE_MAX)
        if tk: notice(tk, f'CLOSED #{i} by its author: {cut(why, CLOSE_MAX)}', 'closed', i)
        return f'ok: #{i} withdrawn' + (f"; its live children {', '.join('#' + str(c) for c in ch)} are obsolete" if ch else '') + '.' + ('\n' + note if note else '')


class Refute:   # `net post finding "<why>" --refutes <ask>`: the ask and its live children become obsolete
    @staticmethod
    def sub(i): return (mem(i) or {}).get('sub')
    @staticmethod
    def apply(aid, m, ids, ctx):
        now = core.now(); summary = ctx['text']; extra = []
        with LOCK:
            for i in ids:
                r = mem(i); r['refuted_by'] = m['id']; par = mem(r.get('parent')); tk = r.get('taker')
                told = sorted({tk, par.get('taker') if par else None} - {None, aid, r['author']})
                if live(r):
                    kids = []
                    def walk(x):
                        for c in children(x):
                            if live(c): kids.append(c['id']); walk(c)
                    walk(r)
                    close(r, 'obsolete', now, f"refuted by #{m['id']}: {cut(summary, CLOSE_MAX)}", by=aid, ev='ask_refuted', post=m['id'],
                          reason=summary[:300], children=kids, told=told, author_told=r['author'] != aid)
                    for x in told: notice(x, f"REFUTED #{i} by {aid} (#{m['id']}): {cut(summary, CLOSE_MAX)}", 'refuted', i)
                    extra.append(f"Ask #{i} is refuted and obsolete" + (f", with its live children {', '.join('#' + str(c) for c in kids)}" if kids else '')
                                 + "; its author sees your reason under CORRECTIONS" + (f", {', '.join(told)} under ANSWERS" if told else '') + '. Its author may ask again.')
                else:
                    log('ask_refuted', ask=i, agent=aid, author=r['author'], sub=r['sub'], taker=tk, post=m['id'], reason=summary[:300], was=r['status'])
                    extra.append(f"#{i} was already {r['status']}; your reason is recorded on it.")
        return ' '.join(extra)
