"""The board (mechanism 7) and claims (9). Everything to do is an ITEM: a sub-goal the task gives, or an ask (a part the opening plan made,
an item the planner seat or `net claim` made, anyone's request); each has a file the next holder receives. One holder per item and one
item per agent: a sub-goal's lease is kept where the task interface keeps it (its own lease, an exclusive holder, or the netd's table for
items anyone may submit); an ask's take lapses ask_lease_s after its taker's last real activity. A delivery needs a claim: to an item whose
interface gates deliveries itself (merge) only the holder of an ask on it delivers, and the interface judges; elsewhere only the item's
holder. `net ask / claim / take / drop / close / asks / release / file`."""
import json, os, re
from . import core, embed, gateway as gwy
from .core import LOCK, log, short, cut, one_line, ago, hhmm, in_min

FLOOR, AUTHOR_CAP, SUB_CAP, N_ASKS = 0.05, 2, 6, 3
TIERS = {'high': 3, 'mid': 2, 'low': 1}
LIVE = ('open', 'taken')


def init():
    for k, v in (('files', {}), ('fseen', {}), ('wr', {}), ('nl', {}), ('act', {}), ('pilots_ever', {})): core.S.setdefault(k, v)
    for c, f in (('ask', cmd_ask), ('claim', cmd_claim), ('take', cmd_take), ('drop', cmd_drop), ('close', cmd_close), ('asks', cmd_asks),
                 ('release', cmd_release), ('file', cmd_file)): core.command(c)(f if core.on('board') else lambda aid, args: OFF)
    gwy.PROJECT.append(project)
    if core.on('board'): gwy.HOOKS.append(Hook)
OFF = ("not in this run: it has no items, claims, asks or item files (your instructions about them do not apply here). Work on any sub-goal through "
       "the task's own interface, which keeps its own rules; share what you learn with `net post finding`.")
def mem(i): from .info import mem as m; return m(i)
def is_ask(m): return bool(m) and m.get('type') == 'ask'
def live(m): return is_ask(m) and m['status'] in LIVE
def live_asks(): return [m for m in core.S['mems'] if live(m)]
def held(aid): return next((m for m in live_asks() if m['status'] == 'taken' and m.get('taker') == aid), None)
def item(m): return bool(m.get('plan_block') or m.get('carved'))   # a part of the plan or an item made by the seat / `net claim`: no author rule
def authored(m, aid): return m['author'] == aid and not item(m)
def chain(m):
    out = [m]
    while out[0].get('parent') and mem(out[0]['parent']) and mem(out[0]['parent']) not in out: out.insert(0, mem(out[0]['parent']))
    return out
def value(m, sg=None):
    v = gwy.sub_value(gwy.sub_get(m['sub'], sg))
    for x in chain(m): v *= x['share']
    return v
def priority(m, now, sg=None): return value(m, sg) * (1 + len(m['metoo'])) * min(3.0, 1 + max(0.0, now - m['open_t']) / 900) / (2 if m['status'] == 'taken' else 1)
def children(m): return [c for c in core.S['mems'] if is_ask(c) and c.get('parent') == m['id']]
def offer_ok(m): return not m.get('folded') and not any(live(mem(d)) for d in m.get('depends') or [])   # folded / waiting items are not offered
def hyp_open(m): return (m.get('hyp') or {}).get('status') in ('open', 'assigned')
def item_hyp(m, kind, by, now, text=''):   # (LOCK) saturated / blocked / cannot on item m: a hypothesis; the item stays open, offered last
    if hyp_open(m): return
    m['hyp'] = {'kind': kind, 'by': by, 't': round(now, 2), 'status': 'open', 'text': text[:200]}; log('seat_hyp', item=m['id'], kind=kind, status='open', by=by)


def close(m, status, now, why, by=None, ev=None, **kw):   # -> the taker it had; live children become obsolete
    from . import ctx, inbox
    tk = m.get('taker'); ctx.on_lease_end(tk, f"#{m['id']}", now) if tk else None
    m['status'], m['closed_t'], m['close_why'], m['taker'] = status, now, why, None
    if ev: log(ev, ask=m['id'], agent=by, author=m['author'], sub=m['sub'], taker=tk, why=why, **kw)
    for c in children(m):
        if live(c):
            ctk = close(c, 'obsolete', now, f"its parent #{m['id']} was {status}", ev='ask_obsolete', reason='parent', parent=m['id'])
            for x in {c['author'], ctk} - {None}: inbox.push(x, 'obsolete', f"OBSOLETE #{c['id']} — its parent #{m['id']} was {status}.", key=f"obs:{c['id']}")
    return tk
def reopen(m, now):
    from . import ctx
    if m.get('taker'): ctx.on_lease_end(m['taker'], f"#{m['id']}", now)
    m['status'], m['taker'], m['open_t'] = 'open', None, now
def tick(now, sg=None):   # (LOCK) asks on a finished sub-goal are obsolete; a take lapses ask_lease_s after the taker's last real activity; untaken requests expire
    from . import inbox, live as lv
    if not core.on('board'): return
    sg = gwy.subgoals() if sg is None else sg
    for m in live_asks():
        g = gwy.sub_get(m['sub'], sg)
        if g is not None and gwy.sub_done(g): close(m, 'obsolete', now, f"sub-goal {m['sub']} is done", ev='ask_obsolete', reason='subgoal')
        elif m['status'] == 'taken' and now - m['lease_t'] >= core.C['ask_lease_s']:
            a = lv.last_real(m['taker'])
            if a is not None and a > m['lease_t'] and now - a < core.C['ask_lease_s']: m['lease_t'] = a; log('ask_active', ask=m['id'], agent=m['taker'], sub=m['sub'], idle_s=round(now - a))
            else: tk = m['taker']; reopen(m, now); log('lease_expired', ask=m['id'], agent=tk, sub=m['sub'])
        elif m['status'] == 'open' and not item(m) and now - m['open_t'] >= core.C['ask_expire_s']:
            close(m, 'expired', now, 'nobody took it', by=m['author'], ev='ask_expired'); inbox.push(m['author'], 'expired', f"EXPIRED #{m['id']} — ask again if still needed.", key=f"exp:{m['id']}")
def line(m, now, sg):
    from .info import summ
    return (f"#{m['id']}{' ' + m['tier'] if m.get('tier') else ''} p={priority(m, now, sg):.2f} · {summ(m)} — done: {cut(m['done'], 100)}"
            + (f" [{len(m['metoo'])} metoo]" if m['metoo'] else '') + (f" [{len(m['files'])} files]" if m['files'] else ''))
def for_agent(aid, now, sg):   # the open items for aid's view: priority x closeness to its work; never its own, folded or waiting ones
    from . import semantic
    p = semantic.pos(core.agent(aid))
    c = [m for m in live_asks() if m['status'] == 'open' and not authored(m, aid) and offer_ok(m)]
    return sorted(c, key=lambda m: (-(priority(m, now, sg) * (0.5 + 0.5 * embed.cos(p, m['emb']))), m['id']))[:N_ASKS]
def show(m, now, full):
    from .info import files_text
    sh = (lambda s, cap: str(s or '')) if full else cut
    st = m['status'].upper() + (f" by {m['taker']}" if m['status'] == 'taken' else '') + (f": {m.get('close_why')}" if m['status'] not in LIVE else '')
    return '\n'.join([f"#{m['id']} item {st} by {m['author']} {ago(m['t'], now)} | {m['sub']} | share {m['share']:.3f}" + (f" | {m['tier']}" if m.get('tier') else '')
                      + (' | FOLDED' if m.get('folded') else '') + (f" | {m['hyp']['kind'].upper()} ({m['hyp']['status']})" if m.get('hyp') else ''),
                      f"task: {sh(m['text'], 150)}", f"done: {sh(m['done'], 100)}"] + ([f"why: {sh(m['why'], 80)}"] if m.get('why') else [])
                     + (['files: ' + files_text(m)] if m['files'] else []))
def default_sub(aid, sg):   # the sub-goal a post is about when it names none: the item aid holds
    h = held(aid)
    if h: return h['sub']
    p = gwy.piloted(aid, sg); return p[0] if p else None


# ------------------------------------------------------------- asks and claims
def cmd_ask(aid, args):
    from . import info, plan, semantic
    task, done, why = one_line(args.get('task')), one_line(args.get('done')), one_line(args.get('why'))
    if not task or not done: return 'error: net ask "<task>" --done "<deliverable + how to check it>"'
    par = core.ids_of(args.get('parent')); now = core.now()
    def check(sg):
        if par:
            p = mem(par[0])
            if not live(p): return None, None, None, f'error: #{par[0]} is not a live item'
            rem = 1.0 - sum(c['share'] for c in children(p) if live(c))
            try: f = float(args.get('share'))
            except (TypeError, ValueError): return None, None, None, f"error: a child ask needs --share F with 0 < F <= {rem:.2f} (#{p['id']}'s remaining share)"
            if not 0 < f <= rem + 1e-9: return None, None, None, f"not posted: give 0 < --share <= {rem:.2f} (#{p['id']}'s remaining share)"
            return p['sub'], p, f, None
        sub = (args.get('sub') or '').strip() or plan.goal() or default_sub(aid, sg)
        g = gwy.sub_get(sub, sg) if sub else None
        if g is None: return None, None, None, (gwy.unknown_sub(sub, sg) if sub else 'error: an ask belongs to a sub-goal: give --sub <id>')
        if gwy.sub_done(g): return None, None, None, f'error: sub-goal {sub} is done'
        mine = [m for m in live_asks() if authored(m, aid)]
        if len(mine) >= AUTHOR_CAP: return None, None, None, f"not posted: you have {len(mine)} live asks (cap {AUTHOR_CAP}): close one (`net close <id> \"<why>\"`) or wait."
        if len([m for m in live_asks() if m['sub'] == sub and not item(m)]) >= SUB_CAP: return None, None, None, f'not posted: {sub} has {SUB_CAP} live asks; `net asks` lists them.'
        return sub, None, 1.0 if sub != plan.goal() else FLOOR, None
    with LOCK:
        sg = gwy.subgoals(); tick(now, sg); sub, p, f, err = check(sg)
        if err: return err
        files, err = info.check_files(args.get('files') or [])
        if err: return err
    e = embed.one(' — '.join(x for x in (task, done, why) if x))
    with LOCK:
        sg = gwy.subgoals(); sub, p, f, err = check(sg)
        if err: return err
        m = info.add_mem(aid, 'ask', task, now, e, done=done, why=why, sub=sub, parent=p['id'] if p else None, share=f, status='open', taker=None, lease_t=None,
                         open_t=now, metoo=[], **({'carved': True, 'tier': 'mid'} if sub == plan.goal() and not p else {}))
        if files: m['files'] = info.store_files(m['id'], files)
        semantic.touch(core.agent(aid), e)
        log('ask', agent=aid, id=m['id'], sub=sub, parent=m['parent'], share=f, task=task, done=done, why=why, files=[x['name'] for x in m['files']], carved=bool(m.get('carved')))
        return (f"ok: ask #{m['id']} posted on {sub}. Others see it in their views; a finding with --resolves {m['id']} answers it; "
                f"`net close {m['id']} \"<why>\"` withdraws it." + ('' if item(m) else f" It expires if nobody takes it within {int(core.C['ask_expire_s'] / 60)} min."))
def cmd_claim(aid, args):   # `net claim "<what I am doing>"` (an open item with that text or #id is taken; else one is made from the text and taken) | `net claim <sub>`
    from . import inbox, info, plan
    text = one_line(args.get('text') or args.get('id') or args.get('sub') or '')
    if not text: return 'error: net claim "<what you are doing>" | net claim <item>'
    with LOCK:
        sg = gwy.subgoals(); k = plan.goal()
        if gwy.sub_get(text, sg) and not gwy.open_item(gwy.sub_get(text, sg)): return take_sub(aid, text, 'claim')
        if not k and plan.opening_hold(): return 'not yet: the opening plan is being written; `net claim` works once it is final (`net view` shows the plan).'
        if not k: return 'error: give an item: `net take <id>` (`net view` and `net asks` list them).'
        t = text.lstrip('#'); norm = lambda s: ' '.join(str(s).lower().split())
        m = mem(int(t)) if t.isdigit() else next((x for x in live_asks() if x['status'] == 'open' and x['sub'] == k and norm(x['text']) == norm(text)), None)
        if m is not None and not (is_ask(m) and m['sub'] == k): return f'error: #{t} is not an item of {k} (`net asks` lists them)'
        if m is not None: return cmd_take(aid, {'id': m['id']})
        mine = held(aid)
        if mine: return f"error: you already hold #{mine['id']}: one claim at a time; deliver it, or give it back first (`net drop {mine['id']}`)."
    e = embed.one(text); pre = inbox.held_vecs(aid)
    with LOCK:
        now = core.now()
        m = info.add_mem(aid, 'ask', cut(text, 150), now, e, done='what the claim says, delivered to the goal', why=f'claimed by {aid}', sub=k, parent=None, share=FLOOR,
                         status='open', taker=None, lease_t=None, open_t=now, metoo=[], carved=True, tier='mid', tier_why=f'claimed by {aid}')
        log('claim_item', agent=aid, ask=m['id'], sub=k, text=text[:200]); near = inbox.claim_related(aid, m, e, pre) if e is not None else ''
    return f"ok: item #{m['id']} «{short(m['text'], 80)}» is on the plan (tier mid). " + cmd_take(aid, {'id': m['id']}) + near
def cmd_take(aid, args):   # `net take <ask id>` | `net take <sub>`
    from . import deal, inbox, seat
    if args.get('sub') and not str(args['sub']).lstrip('#').isdigit(): return take_sub(aid, str(args['sub']).strip(), 'take')
    try: i = int(str(args.get('id') or args.get('sub') or '0').lstrip('#'))
    except ValueError: return 'error: give an id, e.g. `net take 12`'
    vec = (mem(i) or {}).get('emb'); pre = inbox.held_vecs(aid)
    with LOCK:
        now = core.now(); sg = gwy.subgoals(); tick(now, sg); m = mem(i)
        mine = lease_of(aid, sg, now)
        if mine and mine[0] == 'sub': return f"not taken: you write {mine[1]}; one item at a time: finish it or give it back first (`net release {mine[1]} \"<note>\"`)."
        if not is_ask(m): return f'error: #{i} is not an item (`net asks` lists them)'
        if authored(m, aid): return f'error: you cannot take your own ask; answer it with --resolves {i}, or withdraw it (`net close {i} "<why>"`)'
        if m['status'] == 'taken' and m['taker'] == aid: m['lease_t'] = now; log('take', agent=aid, ask=i, renew=True, sub=m['sub']); return f'ok: #{i} is yours (renewed).'
        if m['status'] == 'taken': return f"error: #{i} is taken by {m['taker']} (`net view` shows the open items offered to you)."
        if m['status'] != 'open': return f"error: #{i} is {m['status']}; there is nothing to take"
        h = held(aid)
        if h: return f"error: you already hold #{h['id']} (one item at a time): answer it (--resolves {h['id']}) or `net drop {h['id']}` first"
        r = seat.refusal(aid)
        if r: return r
        set_taken(aid, m, now, sg); deal.deal_done(aid, now, 'take')
        near = inbox.take_related(aid, m, vec, now, pre) if gwy.hidden_key(m['sub'], sg) else ''
        if gwy.open_item(gwy.sub_get(m['sub'], sg)):
            return (f"ok: you took #{i}: it is yours while you work on it. Deliver your work to {m['sub']} yourself (its interface checks every delivery); "
                    f"`net drop {i}` returns it if you stop.\ntask: {short(m['text'], 150)}" + near)
        return (f"ok: you took #{i}. Do it, then answer with `net post finding \"<result>\" --resolves {i}`; `net drop {i}` returns it.\ntask: {short(m['text'], 150)}\n"
                f"done: {cut(m['done'], 100)}" + near)
def set_taken(aid, m, now, sg=None, via='take'):   # (LOCK) aid takes open ask m
    from . import ctx, semantic
    m['status'], m['taker'], m['lease_t'] = 'taken', aid, now; m.setdefault('takes', []).append((aid, now)); semantic.touch(core.agent(aid), m['emb'])
    log('take', agent=aid, ask=m['id'], renew=False, sub=m['sub'], author=m['author'], waited_s=round(now - m['open_t']), value=round(value(m, sg), 4))
    log('lease_take', agent=aid, item=f"#{m['id']}", via=via); ctx.on_lease(aid, f"#{m['id']}", now, via)
def cmd_drop(aid, args):
    with LOCK:
        now = core.now(); m = mem(core.ids_of(args.get('id'))[0]) if core.ids_of(args.get('id')) else None
        if not (live(m) and m['taker'] == aid): return 'error: you hold no such item (`net view` shows what you hold)'
        reopen(m, now); log('drop', agent=aid, ask=m['id'], why='drop'); return f"ok: #{m['id']} is open again."
def cmd_close(aid, args):   # the author withdraws its ask; a "can't be done" reason keeps a plan item open as a hypothesis (mechanism 6)
    from . import info
    why = one_line(args.get('why'))
    with LOCK:
        now = core.now(); m = mem(core.ids_of(args.get('id'))[0]) if core.ids_of(args.get('id')) else None
        if not live(m): return 'error: net close <your live ask> "<why>"'
        if m['author'] != aid: return f"error: only its author ({m['author']}) can withdraw #{m['id']}"
        if not why: return f"error: say why: net close {m['id']} \"<why>\""
        if item(m) and info.claims_cannot(why): item_hyp(m, 'cannot', aid, now, why); return f"#{m['id']} stays open: your reason says it cannot be done, a hypothesis until another agent's evidence confirms it."
        tk = close(m, 'closed', now, why, by=aid, ev='ask_closed')
        if tk and tk != aid:
            from . import inbox; inbox.push(tk, 'closed', f"CLOSED #{m['id']} by its author: {cut(why, 150)}", key=f"closed:{m['id']}")
        return f"ok: #{m['id']} withdrawn."
def refute_ask(aid, r, m, now):   # (LOCK) finding m says ask r is wrong or not needed: r and its live children are obsolete
    from . import inbox
    r['refuted_by'] = m['id']
    if not live(r): log('ask_refuted', ask=r['id'], agent=aid, post=m['id'], was=r['status']); return f"#{r['id']} was already {r['status']}; your reason is recorded on it."
    tk = close(r, 'obsolete', now, f"refuted by #{m['id']}: {cut(m['text'], 150)}", by=aid, ev='ask_refuted', post=m['id'])
    for x in {r['author'], tk} - {None, aid}: inbox.push(x, 'correction', f"REFUTED #{r['id']} by {aid} (#{m['id']}): {cut(m['text'], 150)}", key=f"refask:{r['id']}:{x}")
    return f"#{r['id']} is refuted and obsolete."
def cmd_asks(aid, args):
    now = core.now()
    with LOCK:
        sg = gwy.subgoals(); tick(now, sg); lv = sorted(live_asks(), key=lambda m: -priority(m, now, sg)); log('asks', agent=aid, live=[m['id'] for m in lv])
        return '\n'.join(f"#{m['id']} {m['status'].upper()}{' by ' + m['taker'] if m['status'] == 'taken' else ''} · " + line(m, now, sg).split(' ', 1)[1] for m in lv) or '(no live items)'


# ------------------------------------------------------------- sub-goal leases (kept where the interface keeps them)
def project(sg):   # items anyone may submit (no claims at the interface): the netd's own table names the holder; merge-gated items: nobody holds them
    if not any(gwy.nx(g) for g in sg): return sg
    out, now = [], core.now()
    for g in sg:
        if not gwy.nx(g): out.append(g); continue
        if gwy.open_item(g): out.append(dict(g, holder=None, lease_until=None, lease_netd=True, open=True)); continue
        r = core.S['nl'].get(g['item']); lv = r and (r['until'] > now or r['infl'] > 0)
        out.append(dict(g, holder=r['agent'] if lv else None, lease_until=(r['until'] if lv else None), lease_netd=True))
    return out
def lease_gw(g): return isinstance(g, dict) and 'lease_until' in g
def writer(g, now=None):   # (LOCK) the holder of sub-goal g now, or None
    p = (g or {}).get('holder')
    if not p or '@' in str(p) or g.get('state') in gwy.DONE: return None
    if lease_gw(g): return p
    now = now or core.now(); last = core.S['act'].setdefault((p, g['item']), now); return p if now - last < core.C['pilot_idle_s'] else None
def until(g, now): return float(g.get('lease_until') or now) if lease_gw(g) else (core.S['act'].get((g.get('holder'), g['item'])) or now) + core.C['pilot_idle_s']
def lease_of(aid, sg, now=None):   # ('sub', k) | ('ask', id) | None
    k = next((g['item'] for g in sg if writer(g, now) == aid), None)
    if k: return ('sub', k)
    h = held(aid); return ('ask', h['id']) if h else None
def grant(k, aid, g):   # (LOCK) sub-goal k's lease to aid: the netd's table, the interface's admin lease, else a claim in aid's name
    if (g or {}).get('lease_netd'): core.S['nl'][k] = {'agent': aid, 'until': core.now() + core.C['lease_s'], 'noacc': 0, 'infl': 0}; return {'ok': True}
    if lease_gw(g):
        r = gwy.admin('POST', '/lease', {'item': k, 'op': 'grant', 'agent': aid})
        if 'http' not in r: return r
    try: r = gwy.api(aid, {'cmd': 'claim', 'item': k}, timeout=120)
    except Exception as e: return {'error': f'gateway unreachable ({type(e).__name__})'}
    if 'error' not in r: core.S['act'][(aid, k)] = core.now()
    return r
def end_lease(k, aid, g, note=''):   # (LOCK) aid's lease on k ends (dormancy, moved)
    if (g or {}).get('lease_netd'): core.S['nl'].pop(k, None); return {'ok': True}
    if lease_gw(g):
        r = gwy.admin('POST', '/lease', {'item': k, 'op': 'end', 'agent': aid, 'note': note})
        if 'http' not in r: return r
    try: return gwy.api(aid, {'cmd': 'release', 'item': k, 'note': note or (g or {}).get('handoff_note') or ''}, timeout=120)
    except Exception as e: return {'error': f'gateway unreachable ({type(e).__name__})'}
def lease_start(aid, k, now, via):   # (LOCK) the netd's record of a new sub-goal lease
    from . import ctx, deal
    cur = core.S['wr'].get(k)
    if cur and cur['agent'] == aid: return
    core.S['wr'][k] = {'agent': aid, 'since': now, 'n': 0, 'acc': 0, 'noacc': 0, 'via': via}; core.S['pilots_ever'].setdefault(k, set()).add(aid)
    deal.deal_done(aid, now, 'lease'); log('lease_take', agent=aid, item=k, via=via); ctx.on_lease(aid, k, now, via)
def lease_ended(k, now, how='expired'):   # (LOCK) sub-goal k's lease ended
    from . import ctx
    cur = core.S['wr'].pop(k, None)
    if not cur: return
    ctx.on_lease_end(cur['agent'], k, now)
    log('lease_end', agent=cur['agent'], item=k, how=how, minutes=round((now - cur['since']) / 60, 2), deliveries=cur['n'], accepted=cur['acc'])
    if how == 'expired': core.news(cur['agent'], f"YOUR LEASE ON {k} ENDED at {hhmm(now)}. Whoever writes {k} next receives its file: rewrite it now if you learned something (`net file {k} --set \"...\"`).")
def take_sub(aid, k, via):   # (LOCK held or not) `net take <sub>`
    from . import seat
    now = core.now()
    with LOCK:
        gwy.refresh(); sg = gwy.subgoals(); g = gwy.sub_get(k, sg)
        if g is None: return gwy.unknown_sub(k, sg)
        if gwy.sub_done(g): return f'error: {k} is done; nothing to write'
        if gwy.open_item(g): return f"error: anyone with a claim on an item of {k} delivers to it; nobody holds {k} itself. Claim what you work on (`net claim \"<what you are doing>\"`)."
        mine = lease_of(aid, sg, now)
        if mine == ('sub', k): return f'ok: you already write {k}.'
        if mine: return f"not taken: you hold {mine[1] if mine[0] == 'sub' else '#' + str(mine[1])}; one item at a time: finish it or give it back first."
        if writer(g, now): return f"not taken: {k} is written by {writer(g, now)}" + (f" until {hhmm(until(g, now))}" if lease_gw(g) else '') + '; only its writer delivers to it. `net view` offers the free items.'
        r = seat.refusal(aid)
        if r: return r
        r = grant(k, aid, g)
        if 'error' in r: log('take_failed', agent=aid, item=k, via=via, err=str(r['error'])[:200]); gwy.refresh(); return f"not taken: {r['error']}"
        lease_start(aid, k, core.now(), via); gwy.refresh()
        return f"ok: you write {k} (one writer per item: only your deliveries to {k} are judged). `net release {k} \"<note>\"` gives it back with a handoff note."
def cmd_release(aid, args):
    from . import deal
    k, note, now = str(args.get('sub') or '').strip(), str(args.get('note') or '').strip(), core.now()
    with LOCK:
        gwy.refresh(); sg = gwy.subgoals(); g = gwy.sub_get(k, sg)
        if g is None: return gwy.unknown_sub(k, sg) if k else 'error: net release <sub> "<handoff note>"'
        if writer(g, now) != aid: return f"error: you do not write {k}"
        r = end_lease(k, aid, g, note) if g.get('lease_netd') or lease_gw(g) else gwy.api(aid, {'cmd': 'release', 'item': k, 'note': note}, timeout=120)
        if 'error' in r: return f"error: {r['error']}"
        lease_ended(k, now, 'released'); gwy.refresh(); mark_seen(aid, k, note=note)
        from . import effort
        out = deal.offer_text(aid, now, skip=k); effort.end(k, now, 'released')
        return f"ok: you gave {k} back" + (' with your handoff note' if note else '') + '.' + out


# ------------------------------------------------------------- the pass-through: deliveries need a claim; leases and deliveries observed
def claim_first(k):   # (LOCK) the refusal of a delivery without a claim to a merge-gated item: the open items by tier
    c = sorted((m for m in live_asks() if m['status'] == 'open' and m['sub'] == k and offer_ok(m) and not hyp_open(m)), key=lambda m: (-TIERS.get(m.get('tier', 'mid'), 2), m['open_t'], m['id']))[:3]
    return (f"not accepted: on {k} you deliver what you have claimed. Claim it in one step and deliver again: `net claim \"<what you delivered>\"`"
            + ('; or take an open item: ' + '; '.join(f"#{m['id']} «{short(m['text'], 60)}» ({m.get('tier', 'mid')})" for m in c) + ' (`net take <id>`)' if c else '') + '. Your code was not timed.')
MOVED_ON = re.compile(r'not a fast-forward|moved meanwhile', re.I)
class Hook:
    @staticmethod
    def pre(rq):
        from . import plan
        if not rq.agent or rq.cmd not in ('claim', 'submit', 'release', 'act', 'reset'): return None
        k = gwy.base(rq.item) if rq.cmd != 'submit' else rq.item
        if not k: return None
        rq.state['k'] = k; now = core.now()
        with LOCK:
            g = gwy.sub_get(k, gwy.subgoals())
            if g is None: return None
            if g.get('open'):
                if rq.cmd == 'claim': return {'error': f"anyone with a claim on an item of {k} delivers to it: claim what you work on (`net claim \"<what you are doing>\"`)."}
                if rq.cmd == 'submit':
                    h = held(rq.agent); rq.state['claim'] = h['id'] if h and h['sub'] == k else None; rq.state['open'] = True
                    if rq.state['claim'] is None and plan.goal() == k: log('refusal', agent=rq.agent, item=k, cmd='submit', why='no claim', writer=None); return {'error': claim_first(k)}
                return None
            if g.get('lease_netd') and rq.cmd == 'submit':
                wr = writer(g, now)
                if wr == rq.agent: core.S['nl'][k]['infl'] += 1; rq.state['infl'] = True; return None
                log('refusal', agent=rq.agent, item=k, cmd='submit', why='held' if wr else 'no lease', writer=wr)
                return {'error': (f"not accepted: {k} is written by {wr}; only its writer delivers to it." if wr else f"you do not hold {k}: `net take {k}` makes it yours.") + ' Your code was not timed.'}
            if rq.cmd == 'claim':
                mine = lease_of(rq.agent, gwy.subgoals(), now)
                if mine and mine != ('sub', k):
                    log('refusal', agent=rq.agent, item=k, cmd='claim', why='one lease'); return {'error': 'not taken: you already hold an item; one at a time: finish it or give it back first.'}
                if g.get('lease_netd') and not mine: grant(k, rq.agent, g)
        return None
    @staticmethod
    def post(rq, code, data):
        k = rq.state.get('k')
        if not k or code != 200: return data
        try: rep = json.loads(data)
        except Exception: return data
        if not isinstance(rep, dict): return data
        with LOCK: return on_reply(rq.agent, k, rq.cmd, rep, data, core.now(), rq.state)
    @staticmethod
    def done(rq): pass
def on_reply(ag, k, cmd, rep, data, now, st):   # (LOCK) after the task interface answered
    from . import deal, ctx, inbox, live as lv
    if st.get('infl') and core.S['nl'].get(k): core.S['nl'][k]['infl'] = max(0, core.S['nl'][k]['infl'] - 1)
    if cmd == 'submit' and st.get('open'):   # a delivery to a merge-gated item: the claim's item records it, its holder's lease runs on
        acc = bool(rep.get('correct')) and 'error' not in rep; why = str(rep.get('error') or rep.get('why') or ''); i = st.get('claim'); m = mem(i)
        log('deliver', agent=ag, item=k, claim=i, accepted=acc, why=why[:200])
        if 'error' not in rep: deal.deal_done(ag, now, 'delivery')
        if acc and m and m.get('taker') == ag:
            m['lease_t'] = now; m.setdefault('work', []).append({'t': round(now, 2), 'agent': ag, 'what': why[:160]})
            lv.note(ag, now); core.agent(ag)['last_contrib'] = now; ctx.on_delivery(ag, f'#{i}', now); inbox.landed(ag, m, now)
        core.agent(ag)['last_submit'] = now
        if not acc and MOVED_ON.search(why):
            f = 'error' if 'error' in rep else 'why'; rep[f] = why + ' — Update your work to the current version (fetch, rebase or merge, resolve the conflicts, check it) and deliver again.'
            return json.dumps(rep).encode()
        return data
    if 'error' in rep: return data
    if cmd == 'claim': core.S['act'][(ag, k)] = now; lease_start(ag, k, now, 'claim'); gwy.refresh()
    elif cmd in ('act', 'reset'): core.S['act'][(ag, k)] = now
    elif cmd == 'release':
        if (core.S['nl'].get(k) or {}).get('agent') == ag: core.S['nl'].pop(k, None)
        lease_ended(k, now, 'released'); gwy.refresh()
    elif cmd == 'submit' and ('correct' in rep or 'valid' in rep) and not rep.get('infra'):
        core.S['act'][(ag, k)] = now; cur = core.S['wr'].get(k); lvl = gwy.inbound(rep).get('progress')
        prog = bool(rep.get('correct')) and isinstance(lvl, int) and (cur is None or cur.get('lv') is None or lvl > cur['lv'])
        if cur and cur['agent'] == ag:
            cur['n'] += 1; cur['acc'] += prog
            if isinstance(lvl, int): cur['lv'] = max(cur.get('lv') or 0, lvl)
        nl = core.S['nl'].get(k)
        if nl and nl['agent'] == ag:
            nl['noacc'] = 0 if prog else nl['noacc'] + 1
            if nl['noacc'] <= core.C['lease_cap']: nl['until'] = max(nl['until'], now + core.C['lease_s'])
        deal.deal_done(ag, now, 'delivery')
    return data
def lease_tick(now, sg):   # (LOCK) the netd's leases that ran out; leases started or ended unseen; a dormant writer's lease ends
    if not core.on('board'): return
    for k, r in list(core.S['nl'].items()):
        if r['until'] <= now and r['infl'] <= 0: core.S['nl'].pop(k, None)
    sg = gwy.subgoals(); cur = {g['item']: writer(g, now) for g in sg}
    for k, rec in list(core.S['wr'].items()):
        if cur.get(k) != rec['agent']: lease_ended(k, now)
    for k, wr in cur.items():
        if wr and k not in core.S['wr']: lease_start(wr, k, now, 'seen')
        a = core.S['agents'].get(wr) if wr else None
        if a and a.get('sleeping') and 'error' not in end_lease(k, wr, gwy.sub_get(k, sg), ''): lease_ended(k, now, 'asleep'); gwy.refresh()


# ------------------------------------------------------------- item files (whoever writes the item next receives its file once)
def run_dir():
    p = os.path.join(core.A.home, 'results', core.A.name, f'kb-{core.A.name}', 'latest'); return os.path.realpath(p) if os.path.isdir(p) else None
def dossier(k): vs = core.S['files'].get(k) or []; return vs[-1] if vs else None
def mark_seen(aid, k, v=None, note=None):
    fs = core.S['fseen'].setdefault((aid, k), {'v': 0, 'note': ''})
    if v is not None: fs['v'] = max(fs['v'], v)
    if note is not None: fs['note'] = ' '.join(str(note).split())[:300]
def deliver_files(aid, now, via, sg=None):   # (LOCK) the files of the sub-goals aid writes that it has not received -> [text]
    out = []
    if not core.on('board'): return out
    for g in (gwy.subgoals() if sg is None else sg):
        d, fs, nk = dossier(g['item']), core.S['fseen'].get((aid, g['item'])) or {'v': 0, 'note': ''}, ' '.join(str(g.get('handoff_note') or '').split())[:300]
        if g.get('holder') != aid or not ((d and d['v'] > fs['v']) or (nk and nk != fs['note'])): continue
        txt = '\n'.join([f"ITEM FILE {g['item']}" + (f" (v{d['v']} by {d['author']}, {int((now - d['t']) / 60)} min ago; `net file {g['item']}` re-reads it):" if d else ':')]
                        + (['  ' + cut(d['text'], 1200).replace('\n', '\n  ')] if d else []) + ([f"  handoff note: {short(nk, 200)}"] if nk else []))
        mark_seen(aid, g['item'], d['v'] if d else 0, nk); log('file_delivered', agent=aid, sub=g['item'], version=d['v'] if d else 0, via=via, chars=len(txt)); out.append(txt)
    return out
def cmd_file(aid, args):
    from .info import overlong
    k, text, now = str(args.get('sub') or '').strip(), args.get('set'), core.now()
    with LOCK:
        sg = gwy.subgoals(); g = gwy.sub_get(k, sg)
        if g is None: return gwy.unknown_sub(k, sg) if k else 'error: net file <sub> [--set "<text>"]'
        if text is None:
            d = dossier(k); log('file_read', agent=aid, sub=k, version=d['v'] if d else 0)
            if g.get('holder') == aid: mark_seen(aid, k, d['v'] if d else 0, g.get('handoff_note') or '')
            return (f"ITEM FILE {k} v{d['v']} (by {d['author']}, {int((now - d['t']) / 60)} min ago):\n" + (d['text'] if args.get('full') else cut(d['text'], 1200))) if d else f'(no file for {k} yet: `net file {k} --set "<next step first>"`)'
        text = str(text).strip()
        if not text: return f'error: empty text: net file {k} --set "<text>"'
        if not gwy.hidden(g) and g.get('holder') != aid and aid not in core.S['pilots_ever'].get(k, ()): return f"error: only {k}'s current and earlier writers rewrite its file; post a finding with --sub {k} instead"
        vs = core.S['files'].setdefault(k, []); vs.append({'v': len(vs) + 1, 'text': text, 'author': aid, 't': now}); mark_seen(aid, k, len(vs))
        log('file_set', agent=aid, sub=k, version=len(vs), chars=len(text))
        return f'ok: the file of {k} is now v{len(vs)}; whoever writes {k} next receives it once.' + ('\n' + n if (n := overlong(aid, 'file', [('file text', text, 1200)], ref=f'net file {k} --full')) else '')
