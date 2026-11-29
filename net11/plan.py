"""The opening plan (config 'plan', net12; research/agent-net-2026-11-13/net12-spec.md 5). It reuses islands.py's opening -- planners,
proposals masked from each other, the last proposer synthesises, a majority merge on timeout, the coverage fix -- WITHOUT membership:
nobody is restricted to a block; no island rooms, joins, sub-islands or dissolution.
  PLANNERS  the first 3 agents released. They get PLAN (no starting point) and are dealt an item when their proposal is in (the
            synthesiser after the final plan). A proposal = islands' blocks (title, deliverables, interfaces, share) + `needs` (the titles of
            the blocks it depends on). The PLAN text asks the planner to read and write in a sub-agent (its own fresh session) and bring
            back only the proposal file.
  GATE      dealable items >= the agents the gate releases at the opening: nobody waits (the others start on dealt items at once). Fewer
            items (one big goal, few parts): the others wait at the gate until the plan is final (the islands' timeouts), and the plan's
            PARTS become the items: asks on the goal with their shares (the first layer of the split tree).
  SHARES    the plan never overrides the task's own weights (coordinator, 2026-11-19): items the task gives keep share 1 and no needs
            boost; the plan groups them (the dealer's spreading, the PLAN line, `net plan`). Parts the plan creates carry their share (the
            ask's own share) and the needs boost 1 + 0.5 x (not-done blocks whose `needs` name its block) (alloc.share).
  SPREAD    the dealer, among the items dealt to the fewest others, prefers blocks with fewer current writers, then draws by v.
  VIEW      a PLAN line (the agent's item's block, its interfaces and needs, the block's other items and their writers); `net plan`;
            `net plan update <block> --share F --needs a,b "<reason>"` (anyone, with a reason; logged).
Re-planning by an agent (raising a block the main line now depends on) is phase 2: not in this module (`net plan update` by hand).
Events: plan_open, plan_propose, plan_synth, plan_final, plan_parts, plan_read, plan_update, plan_deal, gate_open {opening: plan, role:
planner}, gate_held {why: plan}."""
import json, re, threading
from . import core, embed, gateway as gwy
from .core import LOCK, log, short

FORMAT = ('{"blocks": [{"title": "<one sentence: what this block is responsible for>", "deliverables": ["<id or part>", "..."], '
          '"interfaces": "<what it needs from / gives to other blocks>", "share": 0.25, "needs": ["<title of a block this one depends on>"]}, ...]}')
PLK = threading.Lock()
HELP = """the plan of this run and write leases that must be renewed:
  net plan                                    the task's plan: blocks, their items and writers, interfaces, needs (planners: the PLAN text)
  net plan --file <plan.json>                 (planners, at the opening) your plan proposal; the last planner sends the final one
  net plan update <block> --share F --needs a,b "<reason>"     change a block of the plan (anyone, with a reason; logged)
  net keep <item> "<reason>"                  keep the item you write when the network asks you to renew or move: say why the next
                                              minutes will pay off (otherwise give it back and take the untried item it offers)"""


def init():
    if not core.on('plan'): return
    P = core.S.setdefault('plan', {})
    for k, v in (('phase', None), ('mode', None), ('kind', None), ('pool', []), ('sub', None), ('planners', []), ('proposals', {}), ('synth', None),
                 ('t_open', None), ('t_synth', None), ('blocks', []), ('item_block', {}), ('via', None), ('by', None), ('final_t', None), ('dealt', set()),
                 ('held', {})):
        P.setdefault(k, v)
    core.command('plan')(cmd_plan)
    core.every(lambda: core.C['is_tick_s'], loop, 'plan_loop')


def PL(): return core.S['plan']
def final(): return PL()['phase'] == 'final'
def want(): return min(core.C['is_openers'], core.A.count)
def block(bid): return next((b for b in PL()['blocks'] if b['id'] == bid), None)
def label(b): return f"{b['id']} «{short(b['title'], 60)}»"


# ------------------------------------------------------------- the gate: planners first; the others start at once or wait (one big goal)
def open_plan(now, sg, aid):   # (LOCK) the first agent at the gate: how the opening goes
    from . import staffing
    P = PL(); items = len(staffing.dealable(sg, now, aid)); st = staffing.staff(sg, now)
    rel = min(core.A.count, max(staffing.OPEN_MIN, st['useful']))
    P['mode'] = 'open' if items >= rel else 'hold'; P['kind'] = 'subs' if len(sg) >= 2 else 'parts'
    P['pool'] = [g['item'] for g in sg] if P['kind'] == 'subs' else []; P['sub'] = sg[0]['item'] if P['kind'] == 'parts' and sg else None
    P['phase'], P['t_open'] = 'opening', now
    log('plan_open', mode=P['mode'], kind=P['kind'], items=items, released=rel, slots=core.A.count, planners=want())
def gate(aid, now):   # (LOCK) -> True (a planner, released now) / False (held until the plan is final) / None (the usual gate)
    from . import checks, staffing
    P = PL(); a = core.agent(aid); S = core.S
    if a.get('released') or a.get('sleeping'): return None
    sg = gwy.subgoals()
    if not sg: return None
    if P['phase'] is None: open_plan(now, sg, aid)
    if P['phase'] == 'opening' and len(P['planners']) < want():
        P['planners'].append(aid); staffing.gate_open(aid, now, opening='plan', role='planner', mode=P['mode'])
        core.news(aid, plan_text(aid, now)); threading.Thread(target=checks.blind_sync, daemon=True).start()
        return True
    if P['mode'] == 'hold' and not final():
        if aid not in P['held']:
            P['held'][aid] = now; S['held'].setdefault(aid, now)   # the usual gate releases them first come first served once the plan is final
            if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
            log('gate_held', agent=aid, why='plan', planners=len(P['planners']))
        return False
    return None
def planning():   # planners still at their plan (not suggested to sleep: they hold the opening's work)
    P = PL()
    if P['phase'] == 'opening': return {x for x in P['planners'] if x not in P['proposals']}
    if P['phase'] == 'synth': return {P['synth']}
    return set()
def planner_masks(now, sg):   # during the opening a planner must not read the other planners' material
    P = PL()
    return {x: set(P['planners']) - {x} for x in P['planners']} if P['phase'] == 'opening' else {}


def plan_text(aid, now):
    P = PL(); n = want(); left = max(1, int((core.C['is_propose_s'] - (now - (P['t_open'] or now))) / 60) + 1); sg = gwy.subgoals()
    t = (f"PLAN — you are one of the {n} agents who plan this task. "
         + ("The other agents start on items at once." if P['mode'] == 'open' else f"The other {core.A.count - n} slot(s) wait at the gate until the plan is final.")
         + " Write YOUR OWN plan of the whole task: blocks of work, what each needs from the others, and what must come first. The other planners write "
         f"theirs at the same time; you cannot see each other's until all are in (about {left} min left; then the network goes on with what it has). "
         "Whoever of you sends the last proposal writes the final plan from all of them (SYNTHESIS).\n"
         "Do the reading and the writing in a SUB-AGENT (your Agent / Task tool: a fresh session of its own): give it this text, let it read what it "
         "needs and write the proposal file, and bring back only the file; then send it. Your own context stays small for the item you take next: "
         "when your proposal is in, the network deals you an item (STARTING POINT).\n"
         'Each block: "title" = one sentence on what it is responsible for; "deliverables" = what it contains; "interfaces" = what it needs from or '
         'gives to other blocks; "share" = its suggested share of the task\'s value (the shares add up to 1); "needs" = the titles of the blocks it '
         "depends on. Nobody is restricted to a block: the plan groups the work, the network spreads agents over the blocks, and what the main line "
         "depends on comes first.")
    if P['kind'] == 'subs':
        t += (f"\nDeliverables = the {len(P['pool'])} sub-goal ids below (their values come from the task; the plan groups and orders them); every "
              "one must be in exactly one block (a missing one goes to the closest block):\n  "
              + ' · '.join(f"{g['item']} [{', '.join(g.get('tags') or [])}]" for g in sg))
    else:
        t += (f"\nThis task has one big goal (sub-goal {P['sub'] or '?'}): the deliverables are its parts, a few words each. Each part becomes an "
              "item others can take (an ask on the goal with its share of the value); the writer of the goal integrates them.")
    return t + f"\nWrite the plan as JSON in a file and send it with `net plan --file plan.json` (sending again replaces yours):\n  {FORMAT}"


# ------------------------------------------------------------- proposals, synthesis, the final plan
def needs_of(text):   # the `needs` of each block of a proposal, in islands.parse's order ([] where absent)
    t = re.sub(r'^\s*```\w*\s*|\s*```\s*$', '', str(text or ''))
    try: d = json.loads(t)
    except Exception: return []
    if isinstance(d, dict) and 'blocks' not in d and any(k in d for k in ('title', 'deliverables', 'items')): d = {'blocks': [d]}
    B = d if isinstance(d, list) else (d or {}).get('blocks') if isinstance(d, dict) else None
    out = []
    for b in B if isinstance(B, list) else []:
        nd = next((b[k] for k in ('needs', 'depends_on', 'after') if isinstance(b, dict) and k in b), []) if isinstance(b, dict) else []
        out.append([x.strip() for x in re.split(r'[,;\n]', nd)] if isinstance(nd, str) else [str(x) for x in nd] if isinstance(nd, list) else [])
    return [[x for x in L if x] for L in out]
def parse(text):   # -> (blocks with needs (titles), None) or (None, error)
    from . import islands
    blocks, err = islands.parse(text)
    if err: return None, err.replace(islands.FORMAT, FORMAT)
    nd = needs_of(text)
    for i, b in enumerate(blocks): b['needs'] = nd[i] if i < len(nd) else []
    return blocks, None
def cmd_plan(aid, args):   # `net plan` | `net plan --file F` | `net plan update <block> --share F --needs a,b "<reason>"`
    op = str(args.get('op') or ('propose' if args.get('plan') else 'show'))
    if op == 'propose': return propose(aid, args.get('plan') or args.get('text') or '')
    if op == 'update': return update(aid, args)
    with LOCK: return show(aid, core.now())
def propose(aid, text):
    from . import islands
    with LOCK:
        P = PL(); now = core.now()
        if P['phase'] is None: return 'error: the opening has not started yet'
        if P['phase'] == 'final': return 'error: the plan is final. To change a block: `net plan update <block> --share F --needs a,b "<reason>"`.'
        if P['phase'] == 'synth' and aid != P['synth']: return f"error: proposals are closed; {P['synth']} is writing the final plan (the network merges by majority if it does not send one in time)."
        if P['phase'] == 'opening' and aid not in P['planners']: return 'error: only the planners of the opening send plan proposals (`net plan` shows the plan once it is final).'
        blocks, err = parse(text)
        if err: return err
        blocks, rep = islands.clean(blocks, P['pool'], P['kind'])
        if not blocks: return f"error: no block names a known deliverable (unknown: {', '.join(rep['unknown'][:8])})"
        islands.shares(blocks); mins = round((now - P['t_open']) / 60, 1)
        txt = f"{len(blocks)} blocks" + (f"; deliverables covered {len(P['pool']) - len(rep['missing'])} of {len(P['pool'])}" if P['kind'] == 'subs' else '')
        if P['phase'] == 'synth':
            log('plan_propose', agent=aid, blocks=len(blocks), sizes=[len(b['items']) for b in blocks], final=True, minutes=mins, text=text[:6000])
            P['proposals'].setdefault(aid, {'t': now, 'blocks': blocks, 'report': rep}); fin = ('synth', aid, blocks); out = ''
        else:
            P['proposals'][aid] = {'t': now, 'blocks': blocks, 'report': rep}
            log('plan_propose', agent=aid, blocks=len(blocks), sizes=[len(b['items']) for b in blocks], unknown=len(rep['unknown']), dup=len(rep['dup']),
                missing=len(rep['missing']), minutes=mins, text=text[:6000])
            n, w = len(P['proposals']), len(P['planners'])
            out = f"ok: your plan proposal is in ({txt}). Proposals in: {n} of {w}."
            if n < w: return out + deal_planner(aid, now)
            if n == 1: fin = ('single', aid, blocks); out += ' It is the only one.'
            else:
                start_synth(now, 'all in'); core.news(P['synth'], synth_text(now))
                return out + (' All are in: yours was the last, so you write the final plan now (SYNTHESIS below).' if P['synth'] == aid else
                              f" All are in: {P['synth']} sent the last one and writes the final plan." + deal_planner(aid, now))
    r = finalize(*fin)
    return (r if fin[0] == 'synth' else out + ' ' + r)
def deal_planner(aid, now):   # (LOCK) a planner whose part of the plan is done is dealt its item (a STARTING POINT, taken in its name)
    from . import leases, staffing
    P = PL(); sg = gwy.subgoals()
    if aid in P['dealt'] or not core.is_online(aid) or leases.lease_of(aid, sg, now): return ''
    P['dealt'].add(aid); staffing.deal_safe(aid, now, 'release', sg); d = core.S['deal'].get(aid)
    log('plan_deal', agent=aid, item=d.get('key') if d else None, taken=bool(d and d.get('taken')))
    if d and d.get('taken'): return f" The network dealt you {staffing.deal_name(d)}: it is your write lease now (STARTING POINT in your view)."
    return ' No item could be dealt to you now: `net view` shows what is free.'
def start_synth(now, why):   # (LOCK) the last planner to send a proposal writes the final plan
    P = PL(); P['synth'] = max(P['proposals'], key=lambda x: (P['proposals'][x]['t'], P['planners'].index(x) if x in P['planners'] else 99))
    P['phase'], P['t_synth'] = 'synth', now
    log('plan_synth', agent=P['synth'], proposals=len(P['proposals']), why=why, rule='last proposer', minutes=round((now - P['t_open']) / 60, 1))
def synth_text(now):
    P = PL(); left = max(1, int(core.C['is_synth_s'] / 60))
    L = [f"SYNTHESIS — yours was the last proposal in, so you write the FINAL plan of the task now, from the {len(P['proposals'])} proposal(s) below (yours "
         "is one of them). Merge them into one: keep the groupings most proposals agree on, make every deliverable belong to exactly one block, keep the "
         "interfaces clear, give each block a share (they add up to 1) and its needs (the titles of the blocks it depends on). Do it in a sub-agent if "
         f"it needs reading. Send it within about {left} min with `net plan --file final.json` (same format); otherwise the network merges the proposals by majority."]
    for j, (x, p) in enumerate(P['proposals'].items()):
        L.append(f"PROPOSAL {chr(65 + j)} ({len(p['blocks'])} blocks):")
        L += [f"  {chr(65 + j)}{i} (share {b['share']:.2f}) {short(b['title'], 140)} — deliverables: {', '.join(b['items'])} — interfaces: "
              f"{short(b.get('interfaces') or '', 160)}" + (f" — needs: {', '.join(b.get('needs') or [])}" if b.get('needs') else '') for i, b in enumerate(p['blocks'], 1)]
    return '\n'.join(L)
def resolve_needs(blocks):   # block titles / ids named in `needs` -> block ids (unknown names are dropped and returned)
    def words(s): return set(re.findall(r'\w+', str(s).lower()))
    unknown = []
    for b in blocks:
        ids = []
        for x in b.get('needs') or []:
            xs = str(x).strip(); t = next((c['id'] for c in blocks if c['id'].lower() == xs.lower() or c['title'].strip().lower() == xs.lower()), None)
            if t is None:
                sc = sorted(((len(words(xs) & words(c['title'])) / max(1, len(words(xs) | words(c['title']))), c['id']) for c in blocks), reverse=True)
                t = sc[0][1] if sc and sc[0][0] >= 0.5 else None
            if t is None: unknown.append(xs)
            elif t != b['id'] and t not in ids: ids.append(t)
        b['needs'] = ids
    return unknown
def finalize(via, by, blocks=None):   # (outside LOCK) the final plan; parts become asks; planners holding nothing are dealt their item
    from . import islands
    with PLK:
        with LOCK:
            P = PL()
            if P['phase'] == 'final': return 'error: the plan is already final'
            props = [p['blocks'] for p in P['proposals'].values()]; pool, kind = P['pool'], P['kind']; sg = gwy.subgoals()
        if via == 'majority':
            blocks = islands.majority(props, pool, kind)
            for b in blocks: b['needs'] = next((x.get('needs') or [] for p in props for x in p if x['title'] == b['title']), [])
        elif via == 'none': blocks = [{'title': 'the whole task', 'items': list(pool), 'interfaces': '', 'share': 1.0, 'needs': []}] if kind == 'subs' else []
        with LOCK: blocks, rep = islands.clean([dict(b, items=list(b['items']), needs=list(b.get('needs') or [])) for b in blocks], pool, kind)
        if kind == 'subs': blocks = islands.cover(blocks, pool, sg)
        if not blocks and via != 'none': return 'error: no block has a deliverable'
        islands.shares(blocks)
        for i, b in enumerate(blocks, 1): b['id'] = f'B{i}'
        unknown = resolve_needs(blocks)
        texts = [f"{x} — part of {b['title']}" for b in blocks for x in b['items']] if kind == 'parts' else []
        try: embs = embed.embed(texts) if texts else []
        except Exception: embs = [None] * len(texts)
        now = core.now()
        with LOCK:
            P['blocks'] = [{'id': b['id'], 'title': b['title'], 'items': list(b['items']), 'interfaces': b.get('interfaces') or '', 'share': round(b['share'], 6),
                            'needs': list(b['needs']), 'asks': {}} for b in blocks]
            P['phase'], P['final_t'], P['via'], P['by'] = 'final', now, via, by
            if kind == 'subs': P['item_block'] = {k: b['id'] for b in P['blocks'] for k in b['items']}
            log('plan_final', via=via, by=by, kind=kind, mode=P['mode'], minutes=round((now - P['t_open']) / 60, 1), proposals=len(props),
                blocks=[{'id': b['id'], 'title': b['title'][:200], 'items': b['items'], 'share': b['share'], 'needs': b['needs']} for b in P['blocks']],
                unknown=rep['unknown'][:50], dup=rep['dup'], missing=rep['missing'], needs_unknown=unknown[:20], synth=P.get('synth'))
            if kind == 'parts': make_parts(now, embs)
            for x in P['planners']:
                if x != by: core.news(x, f"PLAN FINAL: {len(P['blocks'])} blocks (via {via}); `net plan` shows it.")
            dl = deal_planner(by, now) if by in P['planners'] else ''
            for x in P['planners']:
                if x != by: deal_planner(x, now)
        return f"ok: the plan is final: {len(P['blocks'])} blocks ({', '.join(b['id'] + ' ' + str(len(b['items'])) for b in P['blocks'])} deliverables)." + dl
def make_parts(now, embs):   # (LOCK) one big goal: every part of the final plan becomes an ask on the goal with its share (value conservation)
    from . import info, leases
    P = PL(); sg = gwy.subgoals(); g = gwy.sub_get(P['sub'], sg); it = iter(embs); ids = []
    author = leases.writer(g, now) if g else None
    author = author or P['by'] or (P['planners'][0] if P['planners'] else 'net')
    for b in P['blocks']:
        for x in b['items']:
            m = info.add_mem(author, 'ask', core.cut(x, 150), now, next(it, None), done=f"deliver it as plan block {b['id']} says"
                             + (f"; interfaces: {short(b['interfaces'], 80)}" if b['interfaces'] else ''), why=f"part of the plan's block {b['id']} «{short(b['title'], 60)}»",
                             sub=P['sub'], parent=None, share=b['share'] / max(1, len(b['items'])), blocking=False, status='open', taker=None, lease_t=None,
                             open_t=now, metoo=[], plan_block=b['id'])
            b['asks'][x] = m['id']; P['item_block'][f"#{m['id']}"] = b['id']; ids.append(m['id'])
    log('plan_parts', sub=P['sub'], author=author, asks=ids, shares=[round(core.S['mems'][i - 1]['share'], 4) for i in ids])


# ------------------------------------------------------------- what the dealer and the values read
def block_of(kind, key, obj):   # the plan block of an item, or None
    P = PL()
    if not final(): return None
    if kind == 'sub': return P['item_block'].get(key)
    return (obj or {}).get('plan_block') or P['item_block'].get((obj or {}).get('sub'))
def block_done(b, sg):   # every item of the block is done (sub-goals done; parts' asks closed)
    from . import asks
    if PL()['kind'] == 'parts': return all(not asks.live(asks.mem(i)) for i in b['asks'].values())
    return all(gwy.sub_done(g) for g in (gwy.sub_get(k, sg) for k in b['items']) if g is not None)
def boost(kind, key, obj):   # alloc's share: 1 for the task's own items; a part the plan created: 1 + 0.5 x not-done blocks whose needs name its block
    if not final() or kind != 'ask' or not (obj or {}).get('plan_block'): return 1.0
    sg = gwy.cached() or []; bid = obj['plan_block']
    return 1.0 + 0.5 * sum(1 for b in PL()['blocks'] if bid in b['needs'] and not block_done(b, sg))
def spread(pool, now, sg):   # (LOCK) the dealer: among the least-dealt items, those of the blocks with the fewest current writers
    from . import asks, leases
    if not final() or not pool: return pool
    cnt = {}
    for g in sg:
        if leases.writer(g, now): b = block_of('sub', g['item'], g); cnt[b] = cnt.get(b, 0) + 1
    for m in asks.live_asks():
        if m['status'] == 'taken': b = block_of('ask', m['id'], m); cnt[b] = cnt.get(b, 0) + 1
    w = {id(it): cnt.get(block_of(it[1], it[2], it[3]), 0) for it in pool}; lo = min(w.values())
    return [it for it in pool if w[id(it)] == lo]


# ------------------------------------------------------------- views and commands
def item_writer(kind, key, sg, now):
    from . import asks, leases
    if kind == 'sub': g = gwy.sub_get(key, sg); return (leases.writer(g, now) if g else None), (g is not None and gwy.sub_done(g))
    m = asks.mem(key); return (m.get('taker') if m and m['status'] == 'taken' else None), not asks.live(m)
def needed_by(bid): return [b['id'] for b in PL()['blocks'] if bid in b['needs']]
def block_items_text(b, sg, now, aid=None, full=False):
    P = PL(); out = []
    for x in b['items']:
        kind, key = ('ask', b['asks'][x]) if P['kind'] == 'parts' and x in b['asks'] else ('sub', x)
        wr, done = item_writer(kind, key, sg, now)
        nm = f"#{key} {short(x, 40)}" if kind == 'ask' else x
        out.append(nm + (' done' if done else f" [{'you' if wr == aid else wr}]" if wr else ' FREE'))
    s = ' · '.join(out); return s if full else short(s, 300)
def you_lines(aid, now):   # (LOCK) the PLAN line of the view
    from . import asks, leases
    P = PL(); sg = gwy.subgoals()
    if P['phase'] in ('opening', 'synth'):
        if aid not in P['planners']: return []
        if P['phase'] == 'synth' and aid == P['synth']: return [f"PLAN: all {len(P['proposals'])} proposal(s) are in; you write the final plan (`net plan` shows the proposals again)."]
        if aid in P['proposals']: return []
        return [f"PLAN: you are one of the {len(P['planners'])} planners: {len(P['proposals'])} proposal(s) in; send yours with `net plan --file plan.json` "
                "(`net plan` shows the PLAN text again; read and write in a sub-agent)."]
    if not final(): return []
    mine = leases.lease_of(aid, sg, now)
    if not mine: return []
    kind, key = mine; obj = gwy.sub_get(key, sg) if kind == 'sub' else asks.mem(key); bid = block_of(kind, key, obj); b = block(bid) if bid else None
    if not b: return []
    nb = needed_by(b['id'])
    return [short(f"PLAN: {leases.lease_text(kind, key)} is in block {label(b)}" + (f" · needs {', '.join(b['needs'])}" if b['needs'] else '')
                  + (f" · needed by {', '.join(nb)}" if nb else '') + (f" · interfaces: {short(b['interfaces'], 140)}" if b['interfaces'] else '')
                  + f" · its items: {block_items_text(b, sg, now, aid)} (`net plan` shows the whole plan)", 600)]
def show(aid, now):   # (LOCK) `net plan`
    P = PL(); sg = gwy.subgoals(); log('plan_read', agent=aid, phase=P['phase'])
    if P['phase'] in (None, 'opening', 'synth'):
        if aid in P['planners'] and P['phase'] == 'opening' and aid not in P['proposals']: return plan_text(aid, now)
        if P['phase'] == 'synth' and aid == P['synth']: return synth_text(now)
        return f"The plan is not final yet ({P['phase'] or 'not started'}; {len(P['proposals'])} of {len(P['planners'])} proposal(s) in)."
    task_given = P['kind'] == 'subs'
    L = [f"PLAN (final at minute {int((P['final_t'] - core.T0) / 60)}, via {P['via']}{' by ' + P['by'] if P['by'] else ''}; {len(P['blocks'])} blocks; "
         + ("the items are the task's own sub-goals: their values come from the task, the plan groups and orders them" if task_given else
            f"one big goal {P['sub']}: each part is an ask with its share; needs raise the parts other blocks depend on") + "):"]
    for b in P['blocks']:
        nb = needed_by(b['id'])
        L.append(f"{label(b)} share {b['share']:.2f}" + (f" · needs {', '.join(b['needs'])}" if b['needs'] else '') + (f" · needed by {', '.join(nb)}" if nb else '')
                 + (' · done' if block_done(b, sg) else ''))
        if b['interfaces']: L.append(f"  interfaces: {short(b['interfaces'], 300)}")
        L.append(f"  items: {block_items_text(b, sg, now, aid, full=True)}")
    return '\n'.join(L)
def update(aid, args):   # `net plan update <block> --share F --needs a,b "<reason>"`: anyone, with a reason
    raw, why = str(args.get('block') or '').strip(), core.one_line(args.get('why'))
    with LOCK:
        P = PL(); now = core.now()
        if not final(): return 'error: the plan is not final yet; planners send proposals (`net plan --file`)'
        b = next((x for x in P['blocks'] if x['id'].lower() == raw.lower() or x['title'].strip().lower() == raw.lower()), None)
        if b is None: return f"error: no block {raw!r} (blocks: {', '.join(label(x) for x in P['blocks'])})"
        if len(why) < 10: return f'error: say why (at least 10 characters): net plan update {b["id"]} --share F --needs a,b "<reason>"'
        old = {'share': b['share'], 'needs': list(b['needs'])}; ch = []
        if args.get('share') not in (None, ''):
            try: f = float(args['share'])
            except ValueError: return 'error: --share must be a number, 0 < F <= 1'
            if not 0 < f <= 1: return 'error: --share must be a number, 0 < F <= 1'
            b['share'] = f; ch.append(f"share {old['share']:.2f} -> {f:.2f}")
            if P['kind'] == 'parts':   # the parts' asks carry the share (value conservation is the updater's call)
                from . import asks
                for i in b['asks'].values():
                    m = asks.mem(i)
                    if asks.live(m): m['share'] = f / max(1, len(b['items']))
        if args.get('needs') is not None:
            tmp = [dict(x) for x in P['blocks']]; t = next(x for x in tmp if x['id'] == b['id'])
            t['needs'] = [x.strip() for x in re.split(r'[,;]', str(args['needs'])) if x.strip()]
            unk = resolve_needs([t] + [x for x in tmp if x is not t]); b['needs'] = t['needs']
            ch.append(f"needs {', '.join(old['needs']) or 'none'} -> {', '.join(b['needs']) or 'none'}" + (f" (unknown: {', '.join(unk)})" if unk else ''))
        if not ch: return f'error: give --share F and / or --needs a,b: net plan update {b["id"]} --share F --needs a,b "<reason>"'
        log('plan_update', agent=aid, block=b['id'], old=old, new={'share': b['share'], 'needs': b['needs']}, why=why[:300])
        out = f"ok: block {label(b)} updated: " + '; '.join(ch) + '. Logged with your reason.'
        if P['kind'] == 'subs': out += (" Its items are the task's own sub-goals: the plan shows the share and the needs, but their values come from "
                                        "the task (v does not change); the dealer still spreads agents over the blocks.")
        return out


def loop():
    with LOCK: fin = tick(core.now())
    if fin: finalize(*fin)
def tick(now):   # (LOCK) the opening's timeouts (islands'): proposals is_propose_s, synthesis is_synth_s -> a finalisation, or None
    P = PL(); C = core.C
    if P['phase'] == 'opening' and P['t_open']:
        if P['proposals'] and now - P['t_open'] >= C['is_propose_s']:
            if len(P['proposals']) == 1: x = next(iter(P['proposals'])); return ('single', x, P['proposals'][x]['blocks'])
            start_synth(now, 'timeout'); core.news(P['synth'], synth_text(now))
        elif not P['proposals'] and now - P['t_open'] >= 2 * C['is_propose_s']: return ('none', None, None)
    elif P['phase'] == 'synth' and now - P['t_synth'] >= C['is_synth_s']: return ('majority', P['synth'], None)
    return None
