"""The opening plan (mechanism 8). The first `planners` agents released write their own plans of the whole task at the same time (masked from
each other); the last to send one merges them all (SYNTHESIS; on timeout the network takes the majority / the medoid proposal). A task with
several sub-goals: blocks group them (the others start on dealt items at once). A task with one big goal: the others wait at the gate; first
each planner writes the 20 things users most often do with the program, from what it knows, before reading the files here ("uses", for the
planner seat's map), then blocks of parts; every part becomes an item on the goal with its share, tiered by share (>= 1.5 x the mean: high,
<= 0.5 x: low). Events: plan_open, plan_propose, plan_synth, plan_final, plan_parts, plan_tiers, plan_deal, gate_open, gate_held."""
import json, math, os, re, threading
from . import core, embed, gateway as gwy
from .core import LOCK, log, short

FORMAT = ('{"blocks": [{"title": "<one sentence: what this block is responsible for>", "deliverables": ["<id or part>", "..."], '
          '"interfaces": "<what it needs from / gives to other blocks>", "share": 0.25, "areas": ["<area of the uses it serves>"]}, ...]}')
FORMAT_U = '{"uses": [{"use": "<what users do>", "area": "<area>", "cmd": "<one representative command>"}, ...], "blocks": [...as above...]}'
PLK = threading.Lock()
OPENSBX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'opensbx.py')
BLIND = {}   # planner -> the other planners whose material it cannot read now (applied by opensbx.py to its sandbox)


def init():
    P = core.S.setdefault('plan', {})
    for k, v in (('phase', None), ('mode', None), ('kind', None), ('pool', []), ('sub', None), ('planners', []), ('proposals', {}), ('synth', None),
                 ('t_open', None), ('t_synth', None), ('blocks', []), ('item_block', {}), ('dealt', set()), ('held', {})): P.setdefault(k, v)
    BLIND.clear(); core.command('plan')(cmd_plan if core.on('plan') else lambda aid, args: 'not in this run: it has no opening plan.'); core.every(10, loop, 'plan_loop')
def PL(): return core.S['plan']
def final(): return PL()['phase'] == 'final'
def goal():
    if not core.on('plan'): sg = gwy.subgoals(); return sg[0]['item'] if len(sg) == 1 else None   # no plan: the one big goal, its items from `net claim`
    P = PL(); return P['sub'] if P['phase'] == 'final' and P['kind'] == 'parts' else None   # the one big goal whose parts this plan made
def opening_hold(): P = PL(); return P['mode'] == 'hold' and not final()
def masks_sync():   # (outside LOCK) during the opening each planner cannot read the other planners' material; afterwards nobody is masked
    import subprocess, sys
    with LOCK: P = PL(); want = {x: sorted(set(P['planners']) - {x}) for x in P['planners']} if P['phase'] == 'opening' else {}
    for ag in sorted(set(want) | set(BLIND)):
        new = want.get(ag, [])
        if BLIND.get(ag) == new: continue
        try: r = subprocess.run([sys.executable, '-I', OPENSBX, 'set', core.A.home, ag, ','.join(new)], capture_output=True, text=True, timeout=90); ok = '"ok": true' in r.stdout
        except Exception: ok = False
        with LOCK: log('blind_mask', checker=ag, authors=new, ok=ok)
        if ok: BLIND[ag] = new
def planning():
    P = PL()
    return {x for x in P['planners'] if x not in P['proposals']} if P['phase'] == 'opening' else {P['synth']} if P['phase'] == 'synth' else set()


def gate(aid, now):   # (LOCK) -> True (a planner, released now) / False (held until the plan is final) / None (the usual gate)
    from . import deal
    P = PL(); a = core.agent(aid)
    if a.get('released') or a.get('sleeping') or not core.on('plan'): return None
    sg = gwy.subgoals()
    if not sg: return None
    if P['phase'] is None:
        items = len(deal.dealable(sg, now, aid)); rel = min(core.A.count, max(deal.OPEN_MIN, deal.staff(sg, now)['useful']))
        P['mode'] = 'open' if items >= rel else 'hold'; P['kind'] = 'subs' if len(sg) >= 2 else 'parts'
        P['pool'] = [g['item'] for g in sg] if P['kind'] == 'subs' else []; P['sub'] = sg[0]['item'] if P['kind'] == 'parts' else None
        P['phase'], P['t_open'] = 'opening', now
        log('plan_open', mode=P['mode'], kind=P['kind'], items=items, released=rel, slots=core.A.count, planners=min(core.C['planners'], core.A.count))
    if P['phase'] == 'opening' and len(P['planners']) < min(core.C['planners'], core.A.count):
        P['planners'].append(aid); deal.gate_open(aid, now, opening='plan', role='planner', mode=P['mode']); core.news(aid, plan_text(aid, now))
        if getattr(core.A, 'threads', True) is not False: threading.Thread(target=masks_sync, daemon=True).start()
        return True
    if P['mode'] == 'hold' and not final():
        if aid not in P['held']:
            P['held'][aid] = now; core.S['held'].setdefault(aid, now)
            if aid not in core.S['gate_order']: core.S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(core.S['gate_order']) - 1)
            log('gate_held', agent=aid, why='plan', planners=len(P['planners']))
        return False
    return None
def plan_text(aid, now):
    P = PL(); n = len(P['planners']); left = max(1, int((core.C['propose_s'] - (now - (P['t_open'] or now))) / 60) + 1); sg = gwy.subgoals()
    t = (f"PLAN — you are one of the {min(core.C['planners'], core.A.count)} agents who plan this task. "
         + ("The other agents start on items at once." if P['mode'] == 'open' else 'The other slots wait at the gate until the plan is final.')
         + " Write YOUR OWN plan of the whole task: blocks of work and what each needs from the others. The other planners write theirs at the same time; "
         f"you cannot see each other's until all are in (about {left} min left). Whoever of you sends the last proposal writes the final plan from all of them (SYNTHESIS).\n")
    use = P['kind'] == 'parts' and gwy.hidden(gwy.sub_get(P['sub'], sg)) and core.on('seat')   # the uses feed the planner seat's map
    if use: t += ("FIRST, yourself, before you read any file or start a sub-agent: write the 20 things users most often do with this program, from what you know "
                  "of how such programs are used (not only what the files at hand allow), each with one representative command, as \"uses\" in your plan file. "
                  "Uses that several planners name come first in the planner seat's map. ")
    t += ("Then do the reading and the writing in a SUB-AGENT (your Agent / Task tool: a fresh session of its own) and bring back only the plan file; your own context "
          "stays small for the item you take next. Each block: \"title\" = one sentence; \"deliverables\" = what it contains; \"interfaces\" = what it needs from or gives "
          "to other blocks; \"share\" = its share of the task's value (the shares add up to 1)" + ('; "areas" = the areas of the uses it serves' if use else '') + '.')
    if P['kind'] == 'subs': t += (f"\nDeliverables = the {len(P['pool'])} sub-goal ids below (every one in exactly one block):\n  " + ' · '.join(f"{g['item']} [{', '.join(g.get('tags') or [])}]" for g in sg))
    else: t += f"\nThis task has one big goal ({P['sub']}): the deliverables are its parts, a few words each; each part becomes an item others can take."
    return t + f"\nWrite the plan as JSON in a file and send it with `net plan --file plan.json` (sending again replaces yours):\n  {FORMAT_U if use else FORMAT}"


def parse(text):   # -> (blocks, None) | (None, error)
    try: d = json.loads(re.sub(r'^\s*```\w*\s*|\s*```\s*$', '', str(text or '')))
    except Exception as e: return None, f'error: the plan is not valid JSON ({type(e).__name__}: {str(e)[:120]}). Format:\n  {FORMAT}'
    if isinstance(d, dict) and 'blocks' not in d and any(k in d for k in ('title', 'deliverables', 'items')): d = {'blocks': [d]}
    B = d if isinstance(d, list) else d.get('blocks') if isinstance(d, dict) else None
    if not isinstance(B, list) or not B: return None, f'error: the plan needs a non-empty "blocks" list. Format:\n  {FORMAT}'
    out = []
    for i, b in enumerate(B, 1):
        if not isinstance(b, dict): return None, f'error: block {i} is not an object. Format:\n  {FORMAT}'
        it = next((b[k] for k in ('deliverables', 'items', 'parts') if k in b), [])
        it = [x.strip() for x in re.split(r'[,;\n]', it)] if isinstance(it, str) else [str(x.get('id') or x.get('name') or x.get('title') or json.dumps(x)) if isinstance(x, dict) else str(x) for x in it]
        try: sh = float(b.get('share')); sh = sh if math.isfinite(sh) and sh > 0 else None
        except (TypeError, ValueError): sh = None
        ar = b.get('areas'); ar = [x.strip().lower() for x in (re.split(r'[,;]', ar) if isinstance(ar, str) else ar if isinstance(ar, list) else []) if str(x).strip()]
        itf = b.get('interfaces') or ''
        out.append({'title': str(b.get('title') or b.get('name') or f'block {i}')[:300], 'items': [x[:300] for x in it if x], 'share': sh, 'areas': [str(x)[:40] for x in ar][:8],
                    'interfaces': core.one_line(itf if isinstance(itf, str) else json.dumps(itf))[:600]})
    return out, None
def clean(blocks, pool, kind):   # subs: deliverables -> known sub-goal ids, each in one block, missing ones to the block sharing most tags
    if kind == 'subs':
        low, seen = {p.lower(): p for p in pool}, set()
        for b in blocks:
            b['items'] = [k for k in dict.fromkeys(x if x in pool else low.get(x.strip().strip('`\'"').split(' ')[0].strip('`\'"[]()').lower()) for x in b['items']) if k and k not in seen]
            seen |= set(b['items'])
        blocks = [b for b in blocks if b['items']]
        if blocks:
            tags = {g['item']: set(g.get('tags') or []) for g in gwy.subgoals()}
            for k in [p for p in pool if p not in seen]: max(blocks, key=lambda b: sum(len(tags.get(k, set()) & tags.get(x, set())) for x in b['items'])).setdefault('items', []).append(k)
    else:
        for b in blocks: b['items'] = list(dict.fromkeys(b['items']))
        blocks = [b for b in blocks if b['items']]
    tot = sum(len(b['items']) for b in blocks) or 1; raw = [b['share'] or len(b['items']) / tot for b in blocks]; s = sum(raw) or 1
    for b, r in zip(blocks, raw): b['share'] = r / s
    return blocks
def cmd_plan(aid, args):   # `net plan` | `net plan --file F`
    from . import seat
    text = args.get('plan') or args.get('text')
    if not text:
        with LOCK: return show()
    if PL()['phase'] == 'opening' and gwy.hidden(gwy.sub_get(PL()['sub'] or '', gwy.subgoals())): seat.embed_uses(seat.use_texts(text))   # (outside LOCK)
    with LOCK:
        P = PL(); now = core.now()
        if P['phase'] is None: return 'error: the opening has not started yet'
        if P['phase'] == 'final': return 'error: the plan is final (`net plan` shows it).'
        if P['phase'] == 'synth' and aid != P['synth']: return f"error: proposals are closed; {P['synth']} is writing the final plan."
        if P['phase'] == 'opening' and aid not in P['planners']: return 'error: only the planners of the opening send plan proposals.'
        blocks, err = parse(text)
        if err: return err
        if P['kind'] == 'parts' and gwy.hidden(gwy.sub_get(P['sub'], gwy.subgoals())) and core.on('seat'): seat.uses_from(aid, text, now)
        blocks = clean(blocks, P['pool'], P['kind'])
        if not blocks: return 'error: no block names a known deliverable'
        log('plan_propose', agent=aid, blocks=len(blocks), sizes=[len(b['items']) for b in blocks], final=P['phase'] == 'synth', minutes=round((now - P['t_open']) / 60, 1), text=text[:6000])
        if P['phase'] == 'synth': P['proposals'].setdefault(aid, {'t': now, 'blocks': blocks}); fin = ('synth', aid, blocks); out = ''
        else:
            P['proposals'][aid] = {'t': now, 'blocks': blocks}; n, w = len(P['proposals']), len(P['planners'])
            out = f"ok: your plan proposal is in ({len(blocks)} blocks). Proposals in: {n} of {w}."
            if n < w: return out + deal_planner(aid, now)
            if n == 1: fin = ('single', aid, blocks)
            else:
                start_synth(now, 'all in')
                return out + (' All are in: yours was the last, so you write the final plan now (SYNTHESIS below).' if P['synth'] == aid else f" All are in: {P['synth']} writes the final plan." + deal_planner(aid, now))
    return (out + ' ' if out else '') + finalize(*fin)
def deal_planner(aid, now):   # (LOCK) a planner whose part is done is dealt its item
    from . import board, deal
    P = PL(); sg = gwy.subgoals()
    if aid in P['dealt'] or not core.is_online(aid) or board.lease_of(aid, sg, now): return ''
    P['dealt'].add(aid); d = deal.deal_at_gate(aid, now, 'release', sg); log('plan_deal', agent=aid, item=d.get('key') if d else None, taken=bool(d and d.get('taken')))
    return f" The network dealt you {deal.deal_name(d)} (STARTING POINT in your view)." if d else ' No item could be dealt to you now: `net view` shows what is free.'
def start_synth(now, why):   # (LOCK)
    P = PL(); P['synth'] = max(P['proposals'], key=lambda x: (P['proposals'][x]['t'], P['planners'].index(x) if x in P['planners'] else 99)); P['phase'], P['t_synth'] = 'synth', now
    log('plan_synth', agent=P['synth'], proposals=len(P['proposals']), why=why, rule='last proposer', minutes=round((now - P['t_open']) / 60, 1))
    L = [f"SYNTHESIS — yours was the last proposal in, so you write the FINAL plan now, from the {len(P['proposals'])} proposal(s) below (yours is one of them): keep the "
         "groupings most proposals agree on, every deliverable in exactly one block, clear interfaces, shares adding up to 1. Do it in a sub-agent if it needs reading. "
         f"Send it within about {max(1, int(core.C['synth_s'] / 60))} min with `net plan --file final.json` (same format); otherwise the network merges by majority."]
    for j, p in enumerate(P['proposals'].values()):
        L += [f"PROPOSAL {chr(65 + j)} ({len(p['blocks'])} blocks):"] + [f"  {chr(65 + j)}{i} (share {b['share']:.2f}) {short(b['title'], 140)} — deliverables: {', '.join(b['items'])}"
                                                                      + (f" — interfaces: {short(b['interfaces'], 160)}" if b['interfaces'] else '') for i, b in enumerate(p['blocks'], 1)]
    core.news(P['synth'], '\n'.join(L))
def majority(props, kind):   # parts: the medoid proposal (titles' embeddings); subs: the sub-goals a strict majority grouped together
    if len(props) == 1: return [dict(b) for b in props[0]]
    if kind != 'subs':
        E = [embed.embed([b['title'] for b in p]) for p in props]
        sim = lambda a, b: sum(max(embed.cos(x, y) for y in E[b]) for x in E[a]) / max(1, len(E[a]))
        return [dict(b) for b in props[max(range(len(props)), key=lambda a: (sum(sim(a, b) for b in range(len(props)) if b != a), -a))]]
    pool = PL()['pool']; par = {k: k for k in pool}; votes = {}
    def find(x):
        while par[x] != x: x = par[x]
        return x
    for p in props:
        for b in p:
            for i, x in enumerate(b['items']):
                for y in b['items'][i + 1:]: votes[tuple(sorted((x, y)))] = votes.get(tuple(sorted((x, y))), 0) + 1
    for (x, y), v in votes.items():
        if 2 * v > len(props): par[find(x)] = find(y)
    G = {}
    for k in pool: G.setdefault(find(k), []).append(k)
    return [{'title': max((b for p in props for b in p), key=lambda b: len(set(g) & set(b['items'])))['title'], 'items': g, 'share': None, 'areas': [], 'interfaces': ''} for g in G.values()]
def finalize(via, by, blocks=None):   # (outside LOCK) the final plan; parts become items; planners holding nothing are dealt theirs
    with PLK:
        with LOCK:
            P = PL()
            if P['phase'] == 'final': return 'error: the plan is already final'
            props, kind = [p['blocks'] for p in P['proposals'].values()], P['kind']
        if via == 'majority': blocks = majority(props, kind)
        elif via == 'none': blocks = [{'title': 'the whole task', 'items': list(P['pool']), 'share': 1.0, 'areas': [], 'interfaces': ''}] if kind == 'subs' else []
        with LOCK: blocks = clean([dict(b, items=list(b['items'])) for b in blocks], P['pool'], kind)
        if not blocks and via != 'none': return 'error: no block has a deliverable'
        for i, b in enumerate(blocks, 1): b['id'] = f'B{i}'
        texts = [f"{x} — part of {b['title']}" for b in blocks for x in b['items']] if kind == 'parts' else []
        try: embs = embed.embed(texts) if texts else []
        except Exception: embs = [None] * len(texts)
        now = core.now()
        with LOCK:
            P['blocks'] = [{k: b[k] for k in ('id', 'title', 'items', 'share', 'areas', 'interfaces')} for b in blocks]; P['phase'], P['final_t'] = 'final', now
            if kind == 'subs': P['item_block'] = {k: b['id'] for b in P['blocks'] for k in b['items']}
            log('plan_final', via=via, by=by, kind=kind, mode=P['mode'], minutes=round((now - P['t_open']) / 60, 1), proposals=len(props),
                blocks=[dict({k: b[k] for k in ('id', 'title', 'items', 'share', 'areas')}, needs=[]) for b in P['blocks']], synth=P.get('synth'))
            if kind == 'parts': make_parts(now, embs)
            for x in P['planners']:
                if x != by: core.news(x, f"PLAN FINAL: {len(P['blocks'])} blocks (via {via}); `net plan` shows it.")
            dl = deal_planner(by, now) if by in P['planners'] else ''
            for x in P['planners']:
                if x != by: deal_planner(x, now)
        return f"ok: the plan is final: {len(P['blocks'])} blocks ({', '.join(b['id'] + ' ' + str(len(b['items'])) for b in P['blocks'])} deliverables)." + dl
def make_parts(now, embs):   # (LOCK) every part becomes an item on the goal with its share, tiered by share
    from . import info
    P = PL(); it = iter(embs); ids = []; tot = sum(b['share'] for b in P['blocks']) or 1.0
    author = P.get('synth') or (P['planners'][0] if P['planners'] else 'net')
    for b in P['blocks']:
        for x in b['items']:
            m = info.add_mem(author, 'ask', core.cut(x, 150), now, next(it, None), done=f"deliver it as plan block {b['id']} says" + (f"; interfaces: {short(b['interfaces'], 80)}" if b['interfaces'] else ''),
                             why=f"part of the plan's block {b['id']} «{short(b['title'], 60)}»", sub=P['sub'], parent=None, share=b['share'] / tot / max(1, len(b['items'])),
                             status='open', taker=None, lease_t=None, open_t=now, metoo=[], plan_block=b['id'], area=list(b['areas']))
            P['item_block'][f"#{m['id']}"] = b['id']; ids.append(m['id'])
    log('plan_parts', sub=P['sub'], author=author, asks=ids, shares=[round(core.S['mems'][i - 1]['share'], 4) for i in ids])
    ms = [core.S['mems'][i - 1] for i in ids]; mean = sum(m['share'] for m in ms) / max(1, len(ms))
    for m in ms: m['tier'] = 'high' if m['share'] >= 1.5 * mean else 'low' if m['share'] <= 0.5 * mean else 'mid'; m['tier_why'] = f"from the opening plan (block {m['plan_block']}, share {m['share']:.3f})"
    log('plan_tiers', asks=ids, tiers=[m['tier'] for m in ms])
def block_of(kind, key, obj): P = PL(); return None if not final() else P['item_block'].get(key) if kind == 'sub' else (obj or {}).get('plan_block')
def spread(pool, now, sg):   # (LOCK) among the least-dealt items, those of the blocks with the fewest current writers
    from . import board
    if not final() or not pool: return pool
    cnt = {}
    for g in sg:
        if board.writer(g, now): b = block_of('sub', g['item'], g); cnt[b] = cnt.get(b, 0) + 1
    for m in board.live_asks():
        if m['status'] == 'taken': b = block_of('ask', m['id'], m); cnt[b] = cnt.get(b, 0) + 1
    w = {id(it): cnt.get(block_of(it[1], it[2], it[3]), 0) for it in pool}; lo = min(w.values()); return [it for it in pool if w[id(it)] == lo]
def you_line(aid, now):   # (LOCK) the PLAN line of the view
    from . import board
    P = PL()
    if P['phase'] in ('opening', 'synth') and aid in P['planners'] and aid not in P['proposals']: return ["PLAN: send your plan with `net plan --file plan.json` (`net plan` shows the PLAN text again)."]
    if P['phase'] == 'synth' and aid == P['synth']: return ['PLAN: all proposals are in; you write the final plan (`net plan` shows them again).']
    mine = board.lease_of(aid, gwy.subgoals(), now) if final() else None
    b = next((x for x in P['blocks'] if mine and x['id'] == block_of(mine[0], mine[1], board.mem(mine[1]) if mine[0] == 'ask' else None)), None)
    return [short(f"PLAN: {mine[1] if mine[0] == 'sub' else '#' + str(mine[1])} is in block {b['id']} «{b['title']}»" + (f" · interfaces: {b['interfaces']}" if b['interfaces'] else '') + ' (`net plan` shows the whole plan)', 400)] if b else []
def show():   # (LOCK) `net plan`
    P = PL()
    if P['phase'] in ('opening', 'synth'): return plan_text('', core.now()) if P['phase'] == 'opening' else 'the planners are merging their proposals; the plan is not final yet.'
    if not final(): return 'no plan yet.'
    return f"THE PLAN ({len(P['blocks'])} blocks):\n" + '\n'.join(f"  {b['id']} «{short(b['title'], 120)}» share {b['share']:.2f} — {', '.join(short(x, 40) for x in b['items'][:12])}" for b in P['blocks'])
def loop():
    with LOCK:
        P, C, now, fin = PL(), core.C, core.now(), None
        if P['phase'] == 'opening' and P['t_open']:
            if P['proposals'] and now - P['t_open'] >= C['propose_s']:
                if len(P['proposals']) == 1: x = next(iter(P['proposals'])); fin = ('single', x, P['proposals'][x]['blocks'])
                else: start_synth(now, 'timeout')
            elif not P['proposals'] and now - P['t_open'] >= 2 * C['propose_s']: fin = ('none', None, None)
        elif P['phase'] == 'synth' and now - P['t_synth'] >= C['synth_s']: fin = ('majority', P['synth'], None)
    if fin: finalize(*fin)
    if BLIND or PL()['phase'] == 'opening': masks_sync()
