"""The planner seat (mechanism 12; only on the planned goal while its interface hides its judge: the seat stands in for the missing judge).
One of the run's slots ROTATES (not the previous seat while another will do; seated in the last 3 rounds last; a claim is paused for the
round, never taken); a round without a counted mark for seat_mark_s ends and goes to another agent. Three duties: (1) the MAP BY USE: the
opening planners' uses (merged by meaning, ranked by how many named them) and the seat's own `net mark use`; it checks progress itself on
the reference and on main and notes it (`net mark progress`, a "can't be done" note is a hypothesis); (2) the HYPOTHESES: findings, notes and
saturated / blocked / cannot marks stay open until another agent's evidence confirms them; it assigns someone to falsify them; (3) ITEMS: new,
split, tier, fold. Rounds: the opening, seat_gap_s after the last, or earlier on: no open item, an item without an accepted delivery for
seat_stall_s, a report, an objection. Events: seat_round, seat_round_end, seat_wait, seat_mark, seat_item, seat_use, seat_report,
seat_object, seat_hyp, hypothesis_status."""
import json, re
from . import core, gateway as gwy
from .core import LOCK, log, short, cut, one_line

KINDS = ('new', 'split', 'tier', 'fold', 'saturated', 'area', 'use', 'progress', 'falsify', 'confirm', 'refute', 'done')
FREE = ('area', 'use', 'progress')
RANK = {'high': 3, 'mid': 2, 'low': 1}
USE_SIM, USES_SHOWN = 0.82, 15


def init():
    core.S.setdefault('seat', {'cur': None, 'n': 0, 'last_end': None, 'log': [], 'reports': [], 'objections': [], 'prev': None, 'fired': [], 'seated': [], 'uses': [], 'progress': {}})
    for c, f in (('ledger', cmd_ledger), ('mark', cmd_mark), ('report', cmd_report), ('object', cmd_object)): core.command(c)(f if core.on('seat') else lambda aid, args: 'not in this run: it has no planner seat.')
    core.every(30, loop, 'seat_loop')
def SE(): return core.S['seat']
def goal(sg=None):
    from . import plan
    k = plan.goal(); return k if k and gwy.hidden(gwy.sub_get(k, sg)) else None
def cur_of(aid): c = SE()['cur']; return c if c and c['agent'] == aid else None
def busy(aid): return bool(cur_of(aid))
def refusal(aid):
    c = cur_of(aid)
    return f"not taken: you are the planner seat this round (round {c['n']}); finish it (`net ledger`, marks, `net mark done`), then claim." if c else None
def items(k): from . import board; return [m for m in core.S['mems'] if board.is_ask(m) and m['sub'] == k]


# ------------------------------------------------------------- the use list
def use_texts(text):
    try: d = json.loads(re.sub(r'^\s*```\w*\s*|\s*```\s*$', '', str(text or '')))
    except ValueError: return []
    U = d.get('uses') if isinstance(d, dict) else None
    return [f"{x.get('use') or ''}" for x in (U if isinstance(U, list) else [])[:40] if isinstance(x, dict)]
def embed_uses(texts):   # (outside LOCK) the uses' vectors into the cache: add_use (under LOCK) only reads it
    from . import embed
    try: embed.embed([one_line(t)[:160] for t in texts if one_line(t)])
    except Exception: pass
def add_use(aid, use, area, cmd, now):   # (LOCK) a use named by aid, merged with the same use (by meaning) -> new? (None: nothing)
    from . import embed
    use, area = one_line(use)[:160], (one_line(area).lower() or 'general')[:40]
    if not use: return None
    U = SE()['uses']; v = embed.cached(use)
    u = next((u for u in U if u['use'].lower() == use.lower() or (v is not None and embed.cos(embed.cached(u['use']), v) >= USE_SIM)), None)
    new = u is None
    if new: u = {'use': use, 'area': area, 'areas': [area], 'cmds': [], 'by': [], 't': round(now, 2)}; U.append(u)
    elif area not in u['areas']: u['areas'].append(area)
    if aid not in u['by']: u['by'].append(aid)
    if cmd and one_line(cmd) not in u['cmds'] and len(u['cmds']) < 3: u['cmds'].append(one_line(cmd)[:300])
    log('seat_use', by=aid, use=use[:100], area=u['area'], new=new); return new
def uses_from(aid, text, now):   # (LOCK) a plan file's "uses"
    try: d = json.loads(re.sub(r'^\s*```\w*\s*|\s*```\s*$', '', str(text or '')))
    except ValueError: return 0
    U = d.get('uses') if isinstance(d, dict) else None
    return sum(1 for x in (U if isinstance(U, list) else [])[:40] if isinstance(x, dict) and add_use(aid, str(x.get('use') or ''), str(x.get('area') or ''), str(x.get('cmd') or ''), now) is not None)
def ranked(): return sorted(SE()['uses'], key=lambda u: (-len(u['by']), u['t']))
def weights():
    W = {}
    for u in SE()['uses']:
        for a in u['areas']: W[a] = W.get(a, 0) + len(u['by'])
    return W


# ------------------------------------------------------------- item hypotheses
def set_hyp(m, status, now, why):   # (LOCK) confirmed / refuted, told to the holder, whoever said it and whoever was to falsify it
    from . import inbox
    h = m['hyp']; h.update(status=status, t_end=round(now, 2), why=why[:200]); log('seat_hyp', item=m['id'], kind=h['kind'], status=status, why=why[:200])
    for a in {m.get('taker'), h['by'], h.get('to')} - {None}: inbox.push(a, 'hypothesis', f"#{m['id']} «{short(m['text'], 60)}» marked {h['kind']} is {status.upper()}: {short(why, 140)}.", key=f"hyp:{m['id']}:{status}")
def hyp_tick(k, now):   # (LOCK) an accepted delivery on the item after the mark (by someone else) refutes it
    from . import board
    for m in items(k):
        h = m.get('hyp')
        if board.hyp_open(m):
            w = [x for x in m.get('work') or [] if x['t'] > h['t'] and x.get('agent') != h['by']]
            if w: set_hyp(m, 'refuted', now, f"{w[0]['agent']} delivered on it after the mark")
def hyp_rec(i):   # what hypothesis i is about: a finding, or the seat's progress note D<n>
    from . import info
    return next((d for d in SE()['log'] if f"D{d['id']}" == i), None) if str(i).startswith('D') else info.mem(i)


# ------------------------------------------------------------- the rounds
def loop():
    with LOCK: tick(core.now())
def tick(now):   # (LOCK)
    from . import board, inbox, plan
    k = goal()
    if not k or not plan.final(): return
    S = SE(); cur = S['cur']; hyp_tick(k, now)
    if not core.on('seat'): return
    if cur:
        if now - cur['t'] > core.C['seat_round_max_s']: end_round(now, 'stuck')
        elif now - cur['t'] >= core.C['seat_mark_s'] and not cur.get('counted'): end_round(now, 'timeout')
        return
    why = trigger(k, now)
    if not why: return
    a = choose(now)
    if not a:
        if S.get('waiting') != why[0]: S['waiting'] = why[0]; log('seat_wait', why=why[0])
        return
    S['waiting'] = None; S['n'] += 1; S['cur'] = cur = {'agent': a, 't': now, 'n': S['n'], 'why': why[0]}; S['seated'].append({'agent': a, 'n': S['n']}); del S['seated'][:-20]
    if why[1]: S['fired'].append(why[1]); del S['fired'][:-300]
    h = board.held(a)
    if h: cur['paused'] = h['id']
    for x in S['reports'] + S['objections']: x['seen'] = True
    log('seat_round', n=S['n'], agent=a, why=why[0], **({'paused': cur['paused']} if cur.get('paused') else {}))
    inbox.push(a, 'seat', f"PLANNER SEAT, round {S['n']} ({why[0]}): you are the planner seat now (one round; you hold no claim meanwhile). Run `net ledger`, do the round it "
                          "describes and end it with `net mark done`.", key=f"seat:{S['n']}")
def trigger(k, now):   # (LOCK) (why a round starts now, the key it fires once under) or None
    from . import board
    S = SE(); C = core.C; F = S['fired']
    if S['n'] == 0: return ('the opening: the map by use', None)
    if [x for x in S['objections'] if not x['seen']]: return ('an objection to a mark', None)
    if [x for x in S['reports'] if not x['seen']]: return ('a report from an agent', None)
    lv = [m for m in items(k) if board.live(m)]; ev = []
    if not [m for m in lv if m['status'] == 'open' and not m.get('folded')]: ev.append(('no open item', f"noopen:{max([m['id'] for m in lv] or [0])}:{len(lv)}"))
    for m in lv:
        if m['status'] == 'taken' and not m.get('folded'):
            last = max([w['t'] for w in m.get('work') or []] + [t for _, t in (m.get('takes') or [])[-1:]] + [m.get('seat_pause_end') or 0])
            if last and now - last >= C['seat_stall_s']: ev.append((f"#{m['id']}: no accepted delivery for {int((now - last) / 60)} min", f"stall:{m['id']}:{round(last)}"))
    for e in ev:
        if e[1] not in F: return e
    if S['last_end'] is not None and now - S['last_end'] >= C['seat_gap_s']: return (f"{int(C['seat_gap_s'] / 60)} min after the last round", None)
    return None
def choose(now):   # (LOCK) rotation: not the previous seat while another will do; seated in the last 3 rounds last, then claim holders
    from . import board, live
    prev = (SE().get('prev') or {}).get('agent')
    pool = [a for a in core.online_agents() if not live.stuck(a)]; pool = [a for a in pool if live.active(a, now)] or pool
    if len(pool) > 1: pool = [a for a in pool if a != prev] or pool
    recent = {r['agent'] for r in SE()['seated'][-3:]}
    return min(pool, key=lambda a: (a in recent, bool(board.held(a)), core.agent(a).get('last_contrib') or 0, a)) if pool else None
def end_round(now, how):   # (LOCK)
    from . import board, ctx
    S = SE(); cur = S['cur']
    if not cur: return
    log('seat_round_end', n=cur['n'], agent=cur['agent'], how=how, marks=sum(1 for d in S['log'] if d['n'] == cur['n']), minutes=round((now - cur['t']) / 60, 1))
    S['prev'] = cur; S['cur'] = None; S['last_end'] = now
    m = board.mem(cur['paused']) if cur.get('paused') else None
    if m: m['seat_pause_end'] = round(now, 2)
    if how == 'done': ctx.on_lease(cur['agent'], f"seat-round-{cur['n']}", now, 'seat')
def on_fresh(aid, now):   # (LOCK) a fresh session of the seat's agent: the duty again
    from . import inbox
    c = cur_of(aid)
    if c: inbox.push(aid, 'seat', f"PLANNER SEAT, round {c['n']} ({c['why']}): you are still the planner seat. Run `net ledger`, do the round and end it with `net mark done`.", key=f"seat:{c['n']}:fresh:{round(now)}")
def duty_line(aid, now):
    c = cur_of(aid)
    return f"YOU ARE THE PLANNER SEAT (round {c['n']}, since minute {int((c['t'] - core.T0) / 60)}: {c['why']}): run `net ledger`, mark, end with `net mark done`." if c else ''


# ------------------------------------------------------------- the ledger
RULES = """PLANNER SEAT — one round, three duties. You hold no claim; you never take a claim away or move anyone: you mark, and the network's
lever is the order in which it offers items.
1. THE MAP BY USE. Below: the areas with their weight (how often their uses were named) and the last progress check, and the use list
   (what users most often do with the program, ranked by how many agents named each use; all of it: `net ledger --uses`). Add uses that are
   missing (`net mark use "<what users do>" --area <area> --cmd '<one representative command>'`). Where you need to know the progress, run a
   few uses yourself on the reference and on main (a fresh clone, built as the task's tips say) and note what you saw (`net mark progress "<what you ran, what
   works, what does not>" --area <area>`). Tier by weight, adjusted by that progress: the heaviest areas that do not work yet get high items
   (`net mark tier <item> --tier high --basis "..."`, `net mark new`); give an item without an area its area (`net mark area <item> --area <area>`).
2. HYPOTHESES. A finding or note saying something cannot be done, and a saturated / blocked mark or report, stays open until checked: assign
   someone to falsify it (`net mark falsify <id> --to <agent> "<how>"`). A saturated or blocked item stays open, only offered last; it is
   confirmed only on another agent's concrete evidence (`net mark confirm <item> --evidence "#<their finding>"`); a delivery on the item after
   the mark refutes it (or `net mark refute <id>`).
3. ITEMS. Make blocks from what the common uses depend on and does not exist yet (`net mark new "<what it delivers>" --area <areas> --tier`),
   split what is too big for one agent (`net mark split <item> "<a> | <b>"`), tier, fold duplicates (`net mark fold <item> [<into>]`).
Each mark but area / use / progress / done needs --basis "<what you saw>" (at most {MAX} a round); end with `net mark done`. A round without
a mark for {MIN} min ends and goes to another agent."""
def cmd_ledger(aid, args):
    with LOCK:
        k = goal()
        if not k: return 'error: the ledger is for a planned goal whose interface hides its judge.'
        return ledger(k, core.now(), bool(args.get('uses')))
def ledger(k, now, all_uses=False):   # (LOCK)
    from . import board
    S = SE(); U = ranked(); W = weights(); P = S['progress']; n = len(U) if all_uses else USES_SHOWN
    hl = lambda p: f" [hypothesis {p['hyp']}: {core.S['hyps'][p['hyp']]['status']}]" if p.get('hyp') in core.S['hyps'] else ''
    L = [RULES.replace('{MAX}', str(core.C['seat_marks_max'])).replace('{MIN}', str(int(core.C['seat_mark_s'] / 60))), '', 'AREAS (weight; last progress check):']
    L += [f"  {a}: {w}" + (f"; minute {int((P[a]['t'] - core.T0) / 60)} {P[a]['by']}: {short(P[a]['text'], 110)}{hl(P[a])}" if a in P else '; not checked') for a, w in sorted(W.items(), key=lambda kv: -kv[1])]
    L += ['', f"USES ({len(U)}, by how many agents named each):"] + [f"  [{u['area']}] {short(u['use'], 90)} — {len(u['by'])}" + (f": `{short(u['cmds'][0], 90)}`" if u['cmds'] else '') for u in U[:n]]
    if len(U) > n: L.append(f"  ... {len(U) - n} more: net ledger --uses")
    its = [m for m in items(k) if board.live(m)]
    L += ['', f"ITEMS ({len(its)} live):"] + [f"  #{m['id']} {m.get('tier', 'mid')} {m['status']}{' by ' + m['taker'] if m.get('taker') else ''} [{', '.join(m.get('area') or []) or 'no area'}]"
                                              f"{' FOLDED' if m.get('folded') else ''}{' ' + m['hyp']['kind'].upper() + ' (' + m['hyp']['status'] + ')' if m.get('hyp') else ''} «{short(m['text'], 80)}»" for m in its[:60]]
    H = [(i, h) for i, h in core.S['hyps'].items() if h['status'] in ('open', 'assigned')]
    L += ['', 'HYPOTHESES (findings, progress notes D<n>; items marked above):'] + [f"  {'' if str(i).startswith('D') else '#'}{i} {h['status']}{' to ' + h['to'] if h.get('to') else ''}: «{short((hyp_rec(i) or {}).get('text', ''), 90)}»" for i, h in H[-15:]]
    R = [x for x in S['reports'] + S['objections'] if now - x['t'] < 3600]
    if R: L += ['', 'REPORTS / OBJECTIONS (last hour):'] + [f"  {x['by']}: {x.get('kind', 'objection to D' + str(x.get('id')))} {('#' + str(x['item'])) if x.get('item') else ''} «{short(x['text'], 90)}»" for x in R[-12:]]
    return '\n'.join(L)


# ------------------------------------------------------------- marks, reports, objections
def new_item(aid, k, text, now, tier='mid', why='', area=(), split_of=None):   # (LOCK)
    from . import board, info
    r = info.add_mem(aid, 'ask', cut(text, 150), now, None, done='what the item says, delivered to the goal', why=cut(why, 120), sub=k, parent=None, share=board.FLOOR,
                     status='open', taker=None, lease_t=None, open_t=now, metoo=[], carved=True, tier=tier, tier_why=cut(why, 120), area=list(area), **({'split_of': split_of} if split_of else {}))
    log('seat_item', ask=r['id'], tier=tier, area=list(area), split_of=split_of); return r
def cmd_mark(aid, args):
    from . import board, info, inbox, live
    kind = str(args.get('kind') or '').strip(); text = one_line(args.get('text') or ''); basis = one_line(args.get('basis') or '')
    item = str(args.get('item') or '').strip().lstrip('#'); now = core.now()
    if kind not in KINDS: return f"error: net mark <kind>, kind one of {', '.join(KINDS)}"
    if kind == 'use': embed_uses([(item + ' ' + text).strip()])
    with LOCK:
        S = SE(); k = goal(); cur = cur_of(aid)
        if not k: return 'error: marks are for a planned goal whose interface hides its judge.'
        if not cur: return 'error: only the planner seat marks (it gets its round through its inbox); you can `net report` or `net object`.'
        if kind == 'done': end_round(now, 'done'); return f"ok: round {cur['n']} ended. Thank you; take an item again when you continue."
        if kind not in FREE and len(basis) < 10: return 'error: give --basis "<what you saw>" (at least 10 characters)'
        if kind not in FREE and sum(1 for d in S['log'] if d['n'] == cur['n'] and d['kind'] not in FREE) >= core.C['seat_marks_max']: return f"not marked: this round's {core.C['seat_marks_max']} marks are used; end it with `net mark done`."
        if kind != 'area': cur['counted'] = cur.get('counted', 0) + 1
        if kind in ('use', 'progress'):   # (the CLI reads the first word after the kind as the item: here it is part of the text)
            area, t = one_line(args.get('area') or '').lower(), (item + ' ' + text).strip()
            if not t or not area: return f'error: net mark {kind} "<text>" --area <area>' + (" --cmd '<command>'" if kind == 'use' else '')
            d = {'id': len(S['log']) + 1, 'n': cur['n'], 'kind': kind, 'item': None, 'text': t[:300], 'area': area, 't': round(now, 2), 'by': aid}; S['log'].append(d); log('seat_mark', **d)
            if kind == 'use': r = 'added' if add_use(aid, t, area, str(args.get('cmd') or ''), now) else 'merged with the same use'
            else:
                S['progress'][area] = {'t': round(now, 2), 'by': aid, 'text': t[:300]}; r = 'noted'
                if info.hypo_tag(d, now, key=f"D{d['id']}"): S['progress'][area]['hyp'] = f"D{d['id']}"; r += f", as an open hypothesis (it says something cannot be done; `net mark falsify D{d['id']} --to <agent>`)"
            return f"ok: D{d['id']}: {kind} {r} ({area})."
        m = board.mem(int(item)) if item.isdigit() else None; is_item = bool(m and board.is_ask(m) and m['sub'] == k)
        if kind in ('split', 'tier', 'fold', 'saturated', 'area') and not is_item: return f'error: #{item} is not an item of {k} (`net ledger` lists them)'
        d = {'id': len(S['log']) + 1, 'n': cur['n'], 'kind': kind, 'item': f"#{m['id']}" if m else (item or None), 'text': text[:300], 'basis': basis[:300], 't': round(now, 2), 'by': aid}
        if kind == 'new':
            area = [c.strip().lower() for c in str(args.get('area') or '').split(',') if c.strip()]
            if not text or not area: return 'error: net mark new "<what it delivers>" --area <areas> [--tier high|mid|low] --basis "..."'
            d['item'] = f"#{new_item(aid, k, text, now, tier=args.get('tier') if args.get('tier') in RANK else 'mid', why=basis, area=area)['id']}"
        elif kind == 'split':
            parts = [p.strip() for p in text.split('|') if p.strip()]
            if len(parts) < 2: return 'error: net mark split <item> "<child> | <child> | ..." --basis "..."'
            d['children'] = [new_item(aid, k, p, now, tier=m.get('tier', 'mid'), why=f"split of #{m['id']}: {basis}", area=list(m.get('area') or []), split_of=m['id'])['id'] for p in parts]
        elif kind == 'tier':
            tier = args.get('tier') if args.get('tier') in RANK else (text.split()[0].lower() if text.split() and text.split()[0].lower() in RANK else None)   # `tier <item> high`
            if not tier: return 'error: net mark tier <item> --tier high|mid|low --basis "..."'
            d['text'] = f"{m.get('tier', 'mid')} -> {tier}"; m['tier'], m['tier_why'] = tier, basis
        elif kind == 'fold':
            w = text.split()[0].lstrip('#') if text else ''; into = board.mem(int(w)) if w.isdigit() else None
            if w and not (into and board.is_ask(into) and into['id'] != m['id']): return f'error: net mark fold <item> [<the item it duplicates>]: #{w} is not another item'
            m['folded'] = True; d['into'] = f"#{into['id']}" if into else None
        elif kind == 'saturated': board.item_hyp(m, 'saturated', aid, now, basis)
        elif kind == 'area':
            area = [c.strip().lower() for c in str(args.get('area') or text).split(',') if c.strip()]
            if not area: return 'error: net mark area <item> --area <areas>'
            m['area'] = area
        else:   # falsify / confirm / refute: a finding, a progress note held as a hypothesis (D<n>) or an item's hypothesis
            pk = 'D' + item[1:] if item[:1] in ('D', 'd') and item[1:].isdigit() else None
            f = hyp_rec(pk) if pk else info.mem(int(item)) if item.isdigit() else None
            if is_item and board.hyp_open(m): h, f = m['hyp'], None
            elif f and f.get('type') == 'finding': h = core.S['hyps'].setdefault(f['id'], {'status': 'open', 't': round(now, 2)}); f.setdefault('hypothesis', {'status': 'open', 't': round(now, 2)})
            elif f and pk in core.S['hyps']: h = core.S['hyps'][pk]
            else: return f'error: #{item} is not a finding, a progress note held as a hypothesis (D<n>) or an item with an open hypothesis'
            if kind == 'falsify':
                to = str(args.get('to') or '').strip()
                if to not in core.online_agents() or live.stuck(to) or to == aid or to == ((f.get('author') or f.get('by')) if f else h['by']):
                    return 'error: --to <an active agent other than you and the author> (stuck agents are never chosen)'
                h.update(status='assigned', to=to, how=text[:300])
                if f: f['hypothesis']['status'] = 'assigned'
                what = (f"progress note {pk} by {f['by']}" if pk else f"finding #{f['id']} by {f['author']}") + f" («{short(f['text'], 90)}»)" if f else f"the {h['kind']} mark on item #{m['id']} «{short(m['text'], 70)}»"
                inbox.push(to, 'falsify', f"the planner seat asks you to try to falsify {what} with the reference: {short(text, 160)}. Report what you find as a finding, with the commands "
                           "you ran (a delivery on the item refutes a saturated / blocked mark).", key=f"falsify:{item}:{to}")
            elif kind == 'confirm' and not f:
                e = re.search(r'#?(\d+)', str(args.get('evidence') or '')); e = info.mem(int(e.group(1))) if e else None
                if not (e and e.get('type') == 'finding' and e['author'] not in (h['by'], aid)): return f"error: confirm #{m['id']} on another agent's evidence: --evidence \"#<a finding by someone other than {h['by']} and you>\""
                set_hyp(m, 'confirmed', now, f"evidence #{e['id']} by {e['author']}: {short(e['text'], 80)}")
            elif f: h['status'] = f['hypothesis']['status'] = 'confirmed' if kind == 'confirm' else 'refuted'; log('hypothesis_status', id=pk or f['id'], status=h['status'])
            else: set_hyp(m, 'refuted', now, f"the planner seat: {basis}")
        S['log'].append(d); log('seat_mark', **d)
        if is_item and m.get('taker') and kind in ('tier', 'fold', 'saturated', 'split'):
            inbox.push(m['taker'], 'mark', f"the planner seat marked your item #{m['id']} {kind}{' ' + d['text'] if kind in ('tier', 'split') else ''}: {short(basis, 160)} (you decide what to do).", key=f"mark:{d['id']}")
        return f"ok: D{d['id']}: {'new item' if kind == 'new' else kind} {d['item'] or ''}."
def cmd_report(aid, args):
    from . import board
    kind = str(args.get('kind') or ''); text = one_line(args.get('text') or ''); item = str(args.get('item') or '').lstrip('#')
    if kind not in ('big', 'saturated', 'blocked-by'): return 'error: net report big|saturated|blocked-by <item> "<text>"'
    with LOCK:
        if not goal(): return 'error: reports are for a planned goal whose interface hides its judge.'
        now = core.now(); SE()['reports'].append({'t': round(now, 2), 'by': aid, 'kind': kind, 'item': item if item.isdigit() else None, 'text': text[:300], 'seen': False})
        log('seat_report', agent=aid, kind=kind, item=item, text=text[:200]); m = board.mem(int(item)) if item.isdigit() else None
        if kind != 'big' and m and board.is_ask(m): board.item_hyp(m, 'saturated' if kind == 'saturated' else 'blocked', aid, now, text)
        return 'ok: reported to the planner seat (a round will start)' + (f"; #{item} stays open as a hypothesis until someone checks it" if kind != 'big' and m else '') + '.'
def cmd_object(aid, args):
    i = str(args.get('id') or '').lstrip('D'); text = one_line(args.get('text') or '')
    with LOCK:
        if not goal(): return 'error: objections are for a planned goal whose interface hides its judge.'
        if not i.isdigit() or not (0 < int(i) <= len(SE()['log'])) or len(text) < 10: return 'error: net object <decision id, e.g. D7> "<reason, at least 10 characters>"'
        SE()['objections'].append({'t': round(core.now(), 2), 'by': aid, 'id': int(i), 'text': text[:300], 'seen': False}); log('seat_object', agent=aid, id=int(i), text=text[:200])
        return f'ok: your objection to D{i} starts a round of the planner seat.'
