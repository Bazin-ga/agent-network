"""Islands (config 'islands', optional). OPENING SPLIT: the first is_openers agents split the task independently (masked from each other);
the last of them to send a proposal writes the final split from all of them (no answer in time: majority merge). Each block becomes an
ISLAND (the first layer of the ask tree: shares conserved) owning its sub-goals. MEMBERSHIP: the gate releases / wakes agents into islands
that have room (an island's useful slots: free sub-goals, writers, bounded reader work and open asks on its sub-goals, at most is_start
to begin with and is_max in all). DELIVERY ONLY TO THE OWN ISLAND: a lease (take, claim, dealt start, handover) and a delivery on another
island's sub-goal are refused ("take one of its asks or join it"). SUB-ISLANDS: `net island split` moves sub-goals nobody writes into a
child island. ISLAND PROXIMITY: an island's neighbours are its parent, siblings and children plus the is_near closest by meaning. Done
islands dissolve; an island without accepted progress for is_stall_s stalls (no new members until its retry slot). Blind checks are done by
agents of other islands. With one big sub-goal (parts) the islands are groups without the delivery rule (as netd10is)."""
import json, math, re, threading
from . import core, embed, gateway as gwy
from .core import LOCK, log, short

FORMAT = ('{"blocks": [{"title": "<one sentence: what this block is responsible for>", "deliverables": ["<id or part>", "..."], '
          '"interfaces": "<what it needs from / gives to other blocks>", "share": 0.25}, ...]}')
ISLK = threading.Lock()
HELP = """islands (this run splits the task into islands; you write and deliver only your island's sub-goals):
  net split --file <split.json>               (the opening) your split of the whole task into blocks; the synthesiser sends the final one
  net islands                                 all islands: state, share, members, short of people
  net island [<id>]                           your island (or another): deliverables and their writers, asks, neighbours
  net island join <id> "<why>"                move to another island (no reason needed when yours is done, stalled or has nothing left)
  net island split "<what it is responsible for>" --items <ids> [--share F] [--parent <id>]
                                              a sub-island for deliverables of your island that nobody writes"""


def init():
    if not core.on('islands'): return
    I = core.S.setdefault('isl', {})
    for k, v in (('phase', 'opening'), ('openers', []), ('proposals', {}), ('islands', {}), ('next', 1), ('member', {}), ('owner', {}), ('snap_t', 0.0), ('lv', {})): I.setdefault(k, v)
    core.command('island')(cmd_island); core.command('islands')(cmd_islands)
    core.every(lambda: core.C['is_tick_s'], loop, 'islands_loop')


def ISL(): return core.S['isl']
def final(): return ISL()['phase'] == 'final'
def member(aid): return ISL()['member'].get(aid)
def isl(iid): return ISL()['islands'].get(iid)
def label(iid): I = isl(iid); return f"{iid} «{short(I['title'], 60)}»" if I else str(iid)
def live_sub(g): return g is not None and not gwy.sub_done(g) and gwy.sub_value(g) >= 0.05
def allowed(aid, k):   # may aid write / deliver sub-goal k?
    I = ISL(); o = I['owner'].get(k)
    return not final() or I.get('kind') != 'subs' or o in (None, 'I0') or member(aid) == o
def members(iid): return sorted(x for x, i in ISL()['member'].items() if i == iid and core.is_online(x))
def refuse(aid, k):   # the island rule's answer, or None
    from . import asks
    if allowed(aid, k): return None
    o = ISL()['owner'][k]; own = member(aid); al = [m['id'] for m in asks.live_asks() if m['status'] == 'open' and m['sub'] == k][:3]
    log('island_redirect', agent=aid, sub=k, island=o, own=own, asks=al)
    return (f"not delivered: {k} belongs to island {label(o)} (members: {', '.join(members(o)) or 'none now'}). Take one of its asks"
            + (f" ({', '.join('#' + str(i) for i in al)}: `net take <id>`)" if al else ' (`net asks`)') + f" or apply to join it: `net island join {o} \"<why>\"`. "
            f"Your island is {label(own) if own else 'none'}" + (' (`net island` lists its sub-goals).' if own else ' (`net islands` lists them).'))
def same_island(aid, other):
    m = member(aid)
    if final() and m and m != 'I0' and member(other) == m:
        return "error: candidate #{i}'s author {author} is in your island (" + m + "); blind checks are done by agents of other islands (BLIND CHECKS in your view lists the candidates you may take)"
    return None
def opener_masks(now, sg):   # during the opening each opener must not read the other openers' material
    I = ISL()
    return {x: set(I['openers']) - {x} for x in I['openers']} if I['phase'] == 'opening' else {}


class Hook:   # a delivery (or a claim) on another island's sub-goal is answered here and never reaches the task interface
    @staticmethod
    def pre(rq):
        if not rq.agent or not final() or rq.cmd not in ('submit', 'act', 'reset', 'claim'): return None
        k = gwy.base(rq.item) if rq.cmd != 'submit' else rq.item
        with LOCK:
            if gwy.sub_get(k, gwy.cached() or []) is None: return None
            r = refuse(rq.agent, k)
        return {'error': r} if r else None


# ------------------------------------------------------------- the opening split
def init_root(now, sg):
    I = ISL(); I['t_open'] = now; I['kind'] = 'subs' if len(sg) >= 2 else 'parts'
    dl = [g['item'] for g in sg] if I['kind'] == 'subs' else ['the whole task' + (f" (sub-goal {sg[0]['item']})" if sg else '')]
    I['islands']['I0'] = {'id': 'I0', 'parent': None, 'title': 'the whole task (root island)', 'deliverables': dl, 'interfaces': '', 'share': 1.0, 'state': 'open',
                          'created': now, 'via': 'root', 'emb': None, 'last_progress': now, 'staffed_t': None, 'stalled_t': None, 'retry_t': None, 'retry_fails': 0}
    log('island_create', id='I0', parent=None, via='root', kind=I['kind'], deliverables=dl, share=1.0)
def opening_text(aid, now):
    I = ISL(); n = min(core.C['is_openers'], core.A.count); left = max(1, int((core.C['is_propose_s'] - (now - I['t_open'])) / 60) + 1); sg = gwy.subgoals()
    t = (f"OPENING — you are one of the {n} agents who split the task; the other {core.A.count - n} slot(s) wait at the gate until the split is final. Write YOUR OWN "
         f"split of the whole task into blocks (islands). The others write theirs at the same time and you cannot see each other's until all are in (about {left} min "
         "left; then the network goes on with what it has). Whoever of you sends the last proposal then writes the final split from all of them.\n"
         'Each block: "title" = one sentence on what it is responsible for; "deliverables" = what it contains; "interfaces" = what it needs from or gives to other '
         'blocks; "share" = its suggested share of the task\'s value (the shares add up to 1). Each block becomes an island with a small group of agents; agents '
         f"write and deliver only their own island's sub-goals. This run has {core.A.count} agent slots.")
    if I['kind'] == 'subs':
        t += (f"\nDeliverables = the {len(sg)} sub-goal ids below; every one must be in exactly one block (a missing one goes to the closest block):\n  "
              + ' · '.join(f"{g['item']} [{', '.join(g.get('tags') or [])}]" for g in sg))
    else: t += f"\nThis task has one big goal (sub-goal {sg[0]['item'] if sg else '?'}): the deliverables are its modules or parts; name each in a few words."
    return t + f"\nWrite the split as JSON in a file of your worktree and send it with `net split --file split.json` (sending again replaces yours):\n  {FORMAT}"
def parse(text):   # -> (blocks, None) or (None, error)
    t = re.sub(r'^\s*```\w*\s*|\s*```\s*$', '', str(text or ''))
    try: d = json.loads(t)
    except Exception as e: return None, f'error: the split is not valid JSON ({type(e).__name__}: {str(e)[:120]}). Format:\n  {FORMAT}'
    if isinstance(d, dict) and 'blocks' not in d and any(k in d for k in ('title', 'deliverables', 'items')): d = {'blocks': [d]}
    B = d if isinstance(d, list) else (d or {}).get('blocks') if isinstance(d, dict) else None
    if not isinstance(B, list) or not B: return None, f'error: the split needs a non-empty "blocks" list. Format:\n  {FORMAT}'
    out = []
    for i, b in enumerate(B, 1):
        if not isinstance(b, dict): return None, f'error: block {i} is not an object. Format:\n  {FORMAT}'
        it = next((b[k] for k in ('deliverables', 'items', 'subgoals', 'sub_goals', 'parts') if k in b), [])
        it = [x.strip() for x in re.split(r'[,;\n]', it)] if isinstance(it, str) else [str(x.get('id') or x.get('name') or x.get('title') or json.dumps(x)) if isinstance(x, dict) else str(x) for x in it]
        sh = b.get('share')
        try: sh = float(sh) if sh is not None else None; sh = sh if sh is not None and math.isfinite(sh) and sh > 0 else None
        except (TypeError, ValueError): sh = None
        itf = next((b[k] for k in ('interfaces', 'interface', 'dependencies') if k in b), '')
        out.append({'title': str(next((b[k] for k in ('title', 'name', 'responsibility', 'description') if b.get(k)), f'block {i}'))[:300],
                    'items': [x[:300] for x in it if x], 'interfaces': core.one_line(itf if isinstance(itf, str) else json.dumps(itf))[:600], 'share': sh})
    return out, None
def clean(blocks, pool, kind=None):   # subs: items -> known sub-goal ids (deduplicated); -> (blocks, report); kind: the plan's (plan.py), else the islands'
    if (kind or ISL()['kind']) != 'subs':
        for b in blocks: b['items'] = list(dict.fromkeys(b['items']))
        return [b for b in blocks if b['items']], {'unknown': [], 'dup': [], 'missing': []}
    low = {p.lower(): p for p in pool}; unknown, seen = [], {}
    for b in blocks:
        got = []
        for x in b['items']:
            k = x if x in pool else low.get(x.strip().strip('`\'"').strip('. ').split(' ')[0].strip('`\'"[]()').lower())
            if k is None: unknown.append(x)
            elif k not in got: got.append(k)
        b['items'] = got
        for k in got: seen[k] = seen.get(k, 0) + 1
    return [b for b in blocks if b['items']], {'unknown': unknown, 'dup': sorted(k for k, n in seen.items() if n > 1), 'missing': [p for p in pool if p not in seen]}
def shares(blocks):
    tot = sum(len(b['items']) for b in blocks) or 1; raw = [b['share'] if b.get('share') else len(b['items']) / tot for b in blocks]; s = sum(raw) or 1
    for b, r in zip(blocks, raw): b['share'] = r / s
    return blocks
def btext(b, sg): return f"{b['title']}. Deliverables: " + ', '.join(f"{k} [{', '.join((gwy.sub_get(k, sg) or {}).get('tags') or [])}]" for k in b['items']) + f". Interfaces: {b.get('interfaces') or ''}"
def cover(blocks, pool, sg):   # every sub-goal in exactly one block: duplicates stay in the closest block, missing ones go to the closest
    E = embed.embed([btext(b, sg) for b in blocks]); P = dict(zip(pool, embed.embed([f"{k} [{', '.join((gwy.sub_get(k, sg) or {}).get('tags') or [])}]" for k in pool])))
    for k in pool:
        holders = [i for i, b in enumerate(blocks) if k in b['items']]
        best = max(holders or range(len(blocks)), key=lambda i: (embed.cos(P[k], E[i]), -i))
        for i, b in enumerate(blocks):
            if k in b['items'] and i != best: b['items'].remove(k)
        if k not in blocks[best]['items']: blocks[best]['items'].append(k)
    return [b for b in blocks if b['items']]
def majority(props, pool, kind=None):   # subs: sub-goals grouped together by a strict majority of the proposals; parts: the medoid proposal
    if len(props) == 1: return [dict(b) for b in props[0]]
    if (kind or ISL()['kind']) != 'subs':
        E = [embed.embed([b['title'] for b in p]) for p in props]
        sim = lambda a, b: sum(max(embed.cos(x, y) for y in E[b]) for x in E[a]) / max(1, len(E[a]))
        return [dict(b) for b in props[max(range(len(props)), key=lambda a: (sum(sim(a, b) for b in range(len(props)) if b != a), -a))]]
    votes = {}
    for p in props:
        for b in p:
            for i, x in enumerate(b['items']):
                for y in b['items'][i + 1:]: votes[tuple(sorted((x, y)))] = votes.get(tuple(sorted((x, y))), 0) + 1
    par = {k: k for k in pool}
    def find(x):
        while par[x] != x: x = par[x]
        return x
    for (x, y), v in votes.items():
        if 2 * v > len(props): par[find(x)] = find(y)
    G = {}
    for k in pool:
        if any(k in b['items'] for p in props for b in p): G.setdefault(find(k), []).append(k)
    out = []
    for g in sorted(G.values(), key=lambda g: pool.index(g[0])):
        bb = max(((len(set(g) & set(b['items'])) / len(set(g) | set(b['items'])), -pi, -bi, b) for pi, p in enumerate(props) for bi, b in enumerate(p)), key=lambda t: t[:3])[3]
        out.append({'title': bb['title'], 'items': g, 'interfaces': bb.get('interfaces', ''), 'share': None})
    return out
def cmd_propose(aid, args):   # `net split --file F` without an item: a proposal of the opening (or the synthesiser's final split)
    text = args.get('plan') or args.get('text') or ''
    with LOCK:
        I = ISL(); now = core.now()
        if I['phase'] == 'final': return 'error: the split is final. To change it, propose a sub-island (`net island split`).'
        if I['phase'] == 'synth' and aid != I.get('synth'): return f"error: proposals are closed; {I['synth']} is writing the final split (the network merges by majority if it does not send one in time)."
        if I['phase'] == 'opening' and aid not in I['openers']: return 'error: only the agents of the opening send split proposals.'
        blocks, err = parse(text)
        if err: return err
        pool = I['islands']['I0']['deliverables']; blocks, rep = clean(blocks, pool)
        if not blocks: return f"error: no block names a known deliverable (unknown: {', '.join(rep['unknown'][:8])})"
        shares(blocks); txt = f"{len(blocks)} blocks" + (f"; deliverables covered {len(pool) - len(rep['missing'])} of {len(pool)}" if I['kind'] == 'subs' else '')
        mins = round((now - I['t_open']) / 60, 1)
        if I['phase'] == 'synth':
            log('split_propose', agent=aid, blocks=len(blocks), sizes=[len(b['items']) for b in blocks], final=True, minutes=mins, text=text[:6000])
            I['proposals'].setdefault(aid, {'t': now, 'blocks': blocks, 'report': rep}); fin = ('synth', aid, blocks)
        else:
            I['proposals'][aid] = {'t': now, 'blocks': blocks, 'report': rep}
            log('split_propose', agent=aid, blocks=len(blocks), sizes=[len(b['items']) for b in blocks], unknown=len(rep['unknown']), dup=len(rep['dup']),
                missing=len(rep['missing']), minutes=mins, text=text[:6000])
            n, want = len(I['proposals']), len(I['openers'])
            out = f"ok: your split proposal is in ({txt}). Proposals in: {n} of {want}."
            if n < want: return out + ' Until the split is final you stay in the root island and may work on any sub-goal.'
            if n == 1: fin = ('single', aid, blocks); out += ' It is the only one.'
            else:
                start_synth(now, 'all in'); core.news(I['synth'], synth_text(now))
                return out + (' All are in: yours was the last, so you write the final split now (SYNTHESIS below).' if I['synth'] == aid else f" All are in: {I['synth']} sent the last one and writes the final split.")
    r = finalize(*fin)
    return (r if fin[0] == 'synth' else out + ' ' + r) + (f" You are in {label(member(aid))}." if member(aid) else '')
def start_synth(now, why):   # (LOCK) the last opener to send a proposal writes the final split
    I = ISL(); I['synth'] = max(I['proposals'], key=lambda x: (I['proposals'][x]['t'], I['openers'].index(x))); I['phase'], I['t_synth'] = 'synth', now
    log('split_synth', agent=I['synth'], proposals=len(I['proposals']), why=why, rule='last proposer', minutes=round((now - I['t_open']) / 60, 1))
def synth_text(now):
    I = ISL(); left = max(1, int(core.C['is_synth_s'] / 60))
    L = [f"SYNTHESIS — yours was the last proposal in, so you write the FINAL split of the task now, from the {len(I['proposals'])} proposal(s) below (yours is one of them). "
         "Merge them into one: keep the groupings most proposals agree on, make every deliverable belong to exactly one block, keep the interfaces between blocks "
         f"clear, give each block a share (they add up to 1). Send it within about {left} min with `net split --file final.json` (same format); otherwise the network "
         "merges the proposals by majority."]
    for j, (x, p) in enumerate(I['proposals'].items()):
        L.append(f"PROPOSAL {chr(65 + j)} ({len(p['blocks'])} blocks):")
        L += [f"  {chr(65 + j)}{i} (share {b['share']:.2f}) {short(b['title'], 140)} — deliverables: {', '.join(b['items'])} — interfaces: {short(b.get('interfaces') or '', 160)}" for i, b in enumerate(p['blocks'], 1)]
    return '\n'.join(L)
def new_island(parent, b, via, by, emb_, now):   # (LOCK)
    I = ISL(); iid = f"I{I['next']}"; I['next'] += 1
    I['islands'][iid] = {'id': iid, 'parent': parent, 'title': b['title'], 'deliverables': list(b['items']), 'interfaces': b.get('interfaces', ''), 'share': round(b['share'], 6),
                         'state': 'open', 'created': now, 'via': via, 'by': by, 'emb': emb_, 'last_progress': now, 'staffed_t': None, 'stalled_t': None, 'retry_t': None, 'retry_fails': 0}
    log('island_create', id=iid, parent=parent, via=via, by=by, title=b['title'], deliverables=b['items'], interfaces=b.get('interfaces', ''), share=round(b['share'], 6))
    return iid
def reindex(): I = ISL(); I['owner'] = {k: iid for iid, x in I['islands'].items() if x['state'] != 'split' or iid == 'I0' for k in x['deliverables']} if I.get('kind') == 'subs' else {}
def finalize(via, by, blocks=None):   # (outside LOCK) the islands I1..In from the final blocks; the openers are placed first
    from . import leases
    with ISLK:
        with LOCK:
            I = ISL()
            if I['phase'] == 'final': return 'error: the split is already final'
            props = [p['blocks'] for p in I['proposals'].values()]; pool = I['islands']['I0']['deliverables']; sg = gwy.subgoals()
        if via == 'majority': blocks = majority(props, pool)
        elif via == 'none': blocks = [{'title': 'the whole task', 'items': list(pool), 'interfaces': '', 'share': 1.0}]
        with LOCK: blocks, rep = clean([dict(b, items=list(b['items'])) for b in blocks], pool)
        if I['kind'] == 'subs': blocks = cover(blocks, pool, sg)
        if not blocks: return 'error: no block has a deliverable'
        shares(blocks); E = embed.embed([btext(b, sg) for b in blocks]); now = core.now()
        with LOCK:
            ids = [new_island('I0', b, 'final-' + via, by, e, now) for b, e in zip(blocks, E)]
            I['islands']['I0']['deliverables'] = []; I['islands']['I0']['state'] = 'split'; reindex()
            I['phase'], I['final_t'], I['via'] = 'final', now, via
            log('split_final', via=via, by=by, islands=len(ids), blocks=[{'id': i, 'items': len(b['items']), 'share': round(b['share'], 4)} for i, b in zip(ids, blocks)],
                minutes=round((now - I['t_open']) / 60, 1), proposals=len(props), unknown=rep['unknown'][:50], dup=rep['dup'], missing=rep['missing'], synth=I.get('synth'))
            R = rooms(now)
            for x in I['openers']:
                mine = leases.lease_of(x, sg, now); t = I['owner'].get(mine[1]) if mine and mine[0] == 'sub' else None   # a lease keeps its island
                t = t or pick(x, {k: v for k, v in R.items() if v > 0}) or ids[0]; assign(x, t, 'opener'); R[t] = R.get(t, 0) - 1
                core.news(x, f"ISLANDS SET: the split is final ({len(ids)} islands, via {via}). You are in {label(t)}: write and deliver only its sub-goals from now on; "
                             "`net island` shows it, `net islands` all of them.")
        sizes = ', '.join(f"{i} {len(b['items'])}" for i, b in zip(ids, blocks))
        return f"ok: the split is final: {len(ids)} islands ({sizes} deliverables)."


# ------------------------------------------------------------- membership, rooms, the gate
def assign(aid, iid, why, **kw):   # (LOCK)
    I = ISL(); prev = I['member'].get(aid); I['member'][aid] = iid
    x = isl(iid)
    if x and not x.get('staffed_t'): x['staffed_t'] = core.now()
    log('island_member', agent=aid, island=iid, prev=prev, why=why, **kw)
def free_work(iid, now):   # (LOCK) -> (useful slots of the island, its free sub-goals)
    from . import asks, leases, readers, staffing
    x = isl(iid); sg = gwy.subgoals(); dem = {g['item'] for g in staffing.demand(sg, now)}
    subs = [g for g in (gwy.sub_get(k, sg) for k in x['deliverables']) if live_sub(g)]
    free = [g['item'] for g in subs if not leases.writer(g, now) and g['item'] in dem]
    wr = [g for g in subs if leases.writer(g, now)]
    oa = [m for m in asks.work_asks(now, sg) if m['status'] == 'open' and I_of_sub(m['sub']) == iid]
    return len(free) + len(wr) + sum(readers.slots(g['item'], g, now) for g in wr) + len(oa), free
def I_of_sub(k): return ISL()['owner'].get(k)
def room(iid, now):   # (LOCK)
    x = isl(iid)
    if not x or iid == 'I0' or x['state'] != 'open' or x.get('stalled_t'): return 0
    m = len(members(iid)); useful, _ = free_work(iid, now) if ISL().get('kind') == 'subs' else (max(1, len(x['deliverables'])), [])
    need = min(core.C['is_start'] - m, useful - m) if m < core.C['is_start'] else useful - m
    return max(0, min(core.C['is_max'] - m, need))
def rooms(now): return {iid: room(iid, now) for iid in ISL()['islands'] if iid != 'I0'}
def nbrs(iid, depth=0):   # the parent, its children (siblings) and its neighbours, the island's children, the is_near closest by meaning
    I = ISL(); x = isl(iid)
    if not x or iid == 'I0': return []
    out = []
    if x['parent'] and x['parent'] != 'I0' and depth < 8:
        out += [x['parent']] + [j for j, y in I['islands'].items() if y['parent'] == x['parent']] + nbrs(x['parent'], depth + 1)
    out += [j for j, y in I['islands'].items() if y['parent'] == iid]
    out += [j for _, j in sorted(((-embed.cos(x['emb'], y['emb']), j) for j, y in I['islands'].items() if j not in ('I0', iid) and y.get('emb') is not None and y['state'] != 'split'))[:core.C['is_near']]]
    return [j for j in dict.fromkeys(out) if j not in ('I0', iid)]
def pick(aid, R):   # (LOCK) the island for aid among those with room
    from . import semantic
    if not R: return None
    a = core.S['agents'].get(aid) or {}; prev = member(aid)
    if not a.get('released'): return min(R, key=lambda j: (-isl(j)['share'], -R[j], j))
    p = semantic.pos(a); nb = set(nbrs(prev)) if prev else set()
    return min(R, key=lambda j: (j not in nb, -embed.cos(p, isl(j)['emb']), -R[j], -isl(j)['share'], j))
def gate(aid, now):   # (LOCK) -> True / False, or None for the usual gate (a sleeper before the split is final)
    from . import asks, checks, staffing
    I = ISL(); a = core.agent(aid); S = core.S
    if a.get('released') and not a.get('sleeping'): return True
    if not final():
        if a.get('sleeping'): return None
        if len(I['openers']) < min(core.C['is_openers'], core.A.count):
            if not I['openers']: init_root(now, gwy.subgoals())
            I['openers'].append(aid); staffing.gate_open(aid, now, opening='islands', role='opener', island='I0'); assign(aid, 'I0', 'opener')
            core.news(aid, opening_text(aid, now)); threading.Thread(target=checks.blind_sync, daemon=True).start()
            return True
        if aid not in I.setdefault('held', {}):
            I['held'][aid] = now
            if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
            log('gate_held', agent=aid, why='opening', openers=len(I['openers']))
        return False
    if a.get('sleeping') and not a.get('asleep_t'): a['asleep_t'] = now; log('asleep', agent=aid)
    sg = gwy.subgoals(); asks.tick(now, sg); R = {k: v for k, v in rooms(now).items() if v > 0}
    on = core.online_agents(); sleepers = sorted((x for x, b in S['agents'].items() if b.get('sleeping')), key=lambda x: S['agents'][x]['sleeping'])
    never = [x for x in S['gate_order'] if not (S['agents'].get(x) or {}).get('released')] + ([aid] if aid not in S['gate_order'] and not a.get('released') else [])
    k = min(sum(R.values()) - sum(1 for x in on if not member(x)), core.A.count - len(on))
    t = pick(aid, R) if k > 0 and aid in (sleepers + never)[:k] else None
    if t is None:
        if not a.get('released') and aid not in I.setdefault('held', {}):
            I['held'][aid] = now
            if aid not in S['gate_order']: S['gate_order'].append(aid); log('gate_join', agent=aid, idx=len(S['gate_order']) - 1)
            log('gate_held', agent=aid, why='no room')
        return False
    if a.get('sleeping'):
        a['sleeping'] = a['asleep_t'] = None; a['woken'] = now; a['woken_reason'] = 'island'
        log('wake', agent=aid, demand=sum(R.values()), asks=0, online=len(on), reason='island', island=t); assign(aid, t, 'wake'); site = 'wake'
        core.news(aid, f"WOKEN INTO {label(t)}: it is short of people; write and deliver only its sub-goals. `net island` shows it.")
    else:
        staffing.gate_open(aid, now, opening='islands', role='fill', island=t)
        if aid in I.get('held', {}): log('open_release', agent=aid, waited_s=round(now - I['held'].pop(aid), 1), island=t)
        assign(aid, t, 'fill'); site = 'release'
        core.news(aid, f"YOUR ISLAND: {label(t)}. Write and deliver only its sub-goals (one writer per sub-goal; read and help the others). `net island` shows it, `net islands` all of them.")
    staffing.deal_safe(aid, now, site, sg)
    return True


# ------------------------------------------------------------- progress, stalls, dissolution, the timeouts of the opening
def tick(now):   # (LOCK) -> a finalisation to run outside LOCK, or None
    I = ISL(); C = core.C
    if I['phase'] == 'opening' and I.get('t_open'):
        if I['proposals'] and now - I['t_open'] >= C['is_propose_s']:
            if len(I['proposals']) == 1: x = next(iter(I['proposals'])); return ('single', x, I['proposals'][x]['blocks'])
            start_synth(now, 'timeout'); core.news(I['synth'], synth_text(now))
        elif not I['proposals'] and now - I['t_open'] >= 2 * C['is_propose_s']: return ('none', None, None)
    elif I['phase'] == 'synth' and now - I['t_synth'] >= C['is_synth_s']: return ('majority', None, None)
    if not final(): return None
    sg = gwy.subgoals()
    for g in sg:   # progress (the interface's progress count) moves the owning island's clock
        k, lv = g['item'], g.get('progress') or 0; prev = I['lv'].get(k); I['lv'][k] = max(lv, prev or 0)
        if prev is not None and lv > prev and isl(I['owner'].get(k)):
            x = isl(I['owner'][k]); x['last_progress'] = now
            if x.get('stalled_t') or x.get('retry_fails'): log('island_state', id=x['id'], state='open', why='progress')
            x['stalled_t'] = x['retry_t'] = None; x['retry_fails'] = 0
    for iid, x in list(I['islands'].items()):
        if iid == 'I0' or x['state'] != 'open': continue
        subs = [gwy.sub_get(k, sg) for k in x['deliverables']]
        if I['kind'] == 'subs' and subs and not any(live_sub(g) for g in subs): dissolve(iid, now, 'every deliverable done or in polishing'); continue
        if x.get('stalled_t') and now - x['stalled_t'] >= C['is_stall_s'] * 2 ** min(x['retry_fails'], 6):
            x['stalled_t'] = None; x['retry_t'] = now; log('island_state', id=iid, state='open', why='retry slot open', retry_fails=x['retry_fails'])
        elif not x.get('stalled_t') and x.get('staffed_t') and members(iid) and now - max(x['last_progress'], x.get('retry_t') or 0, x['staffed_t']) >= C['is_stall_s']:
            if x.get('retry_t'): x['retry_fails'] += 1
            x['stalled_t'], x['retry_t'] = now, None; log('island_state', id=iid, state='stalled', why='no accepted progress for 30 min', retry_fails=x['retry_fails'], members=members(iid))
            for y in members(iid): core.news(y, f"ISLAND {label(iid)} IS STALLED: no accepted progress for 30 min. You may move to another island (`net island join <id>`, no reason needed now); it gets no new members until its retry slot.")
    if now - I['snap_t'] >= C['is_snap_s']:
        I['snap_t'] = now
        log('islands', phase=I['phase'], islands={iid: {'state': x['state'], 'parent': x['parent'], 'members': members(iid), 'n': len(x['deliverables']), 'room': room(iid, now),
                                                         'share': x['share'], 'stalled': bool(x.get('stalled_t'))} for iid, x in I['islands'].items() if iid != 'I0'},
            held=len(I.get('held', {})), sleeping=sum(1 for a in core.S['agents'].values() if a.get('sleeping')), unassigned=sum(1 for x in core.online_agents() if not member(x)))
    return None
def dissolve(iid, now, why):   # (LOCK)
    x = isl(iid); x['state'], x['done_t'] = 'done', now; ms = [a for a, i in ISL()['member'].items() if i == iid]
    log('island_state', id=iid, state='done', why=why, members=ms)
    for a in ms:
        ISL()['member'][a] = None; log('island_member', agent=a, island=None, prev=iid, why='island done')
        if not core.is_online(a): continue
        R = {k: v for k, v in rooms(now).items() if v > 0}; t = pick(a, {k: v for k, v in R.items() if k in nbrs(iid)} or R)
        if t: assign(a, t, 'island done', prev_island=iid)
        core.news(a, f"ISLAND {label(iid)} IS DONE ({why}). " + (f"You are now in {label(t)}: it is short of people. `net island` shows it." if t else
                     "No island is short of people now: you are in none. Join one (`net islands`, `net island join <id> \"<why>\"`) or go dormant (`net sleep`)."))
def loop():
    with LOCK: fin = tick(core.now())
    if fin: finalize(*fin)


# ------------------------------------------------------------- commands and views
def island_block(aid, iid, now, full=False):   # (LOCK)
    from . import asks, leases
    x = isl(iid); sg = gwy.subgoals(); ms = members(iid); dorm = sorted(a for a, i in ISL()['member'].items() if i == iid and not core.is_online(a))
    L = [f"ISLAND {iid} «{short(x['title'], 120)}» · share {x['share']:.2f} · {x['state'].upper()}" + (' · STALLED (no new members until its retry slot)' if x.get('stalled_t') else '')
         + f" · members {len(ms)} (max {core.C['is_max']}): " + (', '.join('you' if a == aid else a for a in ms) or 'none') + (f" · dormant: {', '.join(dorm)}" if dorm else '')
         + (f" · parent {x['parent']}" if x['parent'] and x['parent'] != 'I0' else '') + f" · neighbours {', '.join(nbrs(iid)) or 'none'}"]
    if ISL().get('kind') == 'subs':
        dl = []
        for k in x['deliverables']:
            g = gwy.sub_get(k, sg); wr = leases.writer(g, now) if g else None
            dl.append(f"{k} L{(g or {}).get('progress', 0)} v{gwy.sub_value(g):.2f}" + (f" [{'you' if wr == aid else wr}]" if wr else ' done' if g and gwy.sub_done(g) else ' FREE' if live_sub(g) else ' polishing'))
        s = '  deliverables: ' + ' · '.join(dl); L.append(s if full else short(s, 900))
    else: L.append('  deliverables (parts): ' + ' · '.join(short(d, 80) for d in x['deliverables']))
    if x.get('interfaces'): L.append('  interfaces: ' + (x['interfaces'] if full else short(x['interfaces'], 240)))
    oa = sorted((m for m in asks.live_asks() if I_of_sub(m['sub']) == iid), key=lambda m: -asks.priority(m, now, sg))[:8 if full else 2]
    if oa: L.append('  asks: ' + ' · '.join(f"#{m['id']} {short(m['text'], 70)} ({'taken by ' + m['taker'] if m['taker'] else 'open'})" for m in oa))
    nb = nbrs(iid)[:4]
    if nb: L.append('  nearby: ' + ' · '.join(f"{j} «{short(isl(j)['title'], 50)}» {isl(j)['state']} {len(members(j))}/{core.C['is_max']}" + (f" SHORT +{room(j, now)}" if room(j, now) else '') for j in nb))
    return '\n'.join(L)
def you_lines(aid, now):   # (LOCK) the opener's status; islands short of people for an agent whose island has nothing for it
    from . import asks, leases, readers
    I = ISL()
    if not final():
        return ([f"OPENING: {len(I['proposals'])} of {len(I['openers'])} split proposal(s) in" + (f"; {I['synth']} writes the final split" if I.get('synth') else '')
                 + '; until the split is final you are in the root island (any sub-goal).'] if aid in I['openers'] else [])
    own = member(aid); sg = gwy.subgoals()
    if leases.lease_of(aid, sg, now) or readers.live(agent=aid, now=now): return []
    if own and isl(own) and isl(own)['state'] == 'open' and free_work(own, now)[1]: return []
    R = sorted(((j, r) for j, r in rooms(now).items() if r > 0), key=lambda t: (t[0] not in nbrs(own), -t[1], t[0]))[:3]
    if not R: return []
    log('island_suggested', agent=aid, islands=[j for j, _ in R])
    return [f"ISLANDS SHORT OF PEOPLE: " + ', '.join(f"{label(j)} +{r}" + (' (neighbour)' if j in nbrs(own) else '') for j, r in R)
            + f". {'Your island has nothing that nobody writes' if own else 'You are in no island'}: join one (`net island join <id> \"<why>\"`) or help as a reader. You decide."]
def view_blocks(aid, now):   # (LOCK)
    own = member(aid)
    if not final(): return []
    return [island_block(aid, own, now)] if own and isl(own) else ['ISLAND: none — you are in no island; `net islands` lists them, `net island join <id> "<why>"` joins one.']
def cmd_islands(aid, args):
    with LOCK:
        I = ISL(); now = core.now(); log('islands_read', agent=aid)
        L = [f"ISLANDS ({I['phase']}; {I.get('kind') or '-'}; you: {member(aid) or 'none'}):"]
        for iid, x in I['islands'].items():
            if iid == 'I0': continue
            r = room(iid, now)
            L.append(f"  {iid} «{short(x['title'], 70)}» {x['state']}" + (' STALLED' if x.get('stalled_t') else '') + f" · share {x['share']:.2f}" + (f" · parent {x['parent']}" if x['parent'] != 'I0' else '')
                     + f" · {len(x['deliverables'])} deliverables · members {len(members(iid))}" + (f": {', '.join(members(iid))}" if members(iid) else '') + (f" · SHORT +{r}" if r else ''))
        return '\n'.join(L)
def cmd_island(aid, args):   # `net island [ID]` | `net island join ID "<why>"` | `net island split "<title>" --items a,b [--share F] [--parent ID]`
    from . import leases
    op = str(args.get('op') or '').strip(); now = core.now()
    if op == 'join': return join(aid, str(args.get('id') or '').strip(), core.one_line(args.get('why')), now)
    if op == 'split': return subsplit(aid, args, now)
    with LOCK:
        iid = str(args.get('id') or '').strip() or member(aid)
        if not iid: return 'You are in no island. ' + cmd_islands(aid, args)
        if not isl(iid) or iid == 'I0': return f"error: no island {iid!r} (`net islands` lists them)"
        log('island_read', agent=aid, island=iid)
        return island_block(aid, iid, now, full=True)
def join(aid, iid, why, now):
    from . import leases
    with LOCK:
        x = isl(iid); own = member(aid); sg = gwy.subgoals()
        if not x or iid == 'I0': return f"error: no island {iid!r} to join (`net islands` lists them)"
        if x['state'] == 'split': return f"error: {iid} has no deliverables of its own; join one of its sub-islands"
        if own == iid: return f'error: you are already in {iid}'
        mine = leases.lease_of(aid, sg, now)
        if mine and mine[0] == 'sub' and I_of_sub(mine[1]) not in (iid, None, 'I0'): return f"not moved: you write {mine[1]} of {own}; give it back first (`net release {mine[1]} \"<note>\"`)."
        if len(members(iid)) >= core.C['is_max']:
            log('island_join_refused', agent=aid, island=iid, why='full', reason=why)
            return f"not moved: {label(iid)} is full ({len(members(iid))} of {core.C['is_max']} members). Take one of its asks (`net asks`), or ask its members to split a sub-island for what nobody does there."
        auto = not own or not isl(own) or isl(own)['state'] != 'open' or bool(isl(own).get('stalled_t')) or not free_work(own, now)[1]
        if not auto and not why:
            log('island_join_refused', agent=aid, island=iid, why='no reason', reason=why)
            return f"not moved: say why: `net island join {iid} \"<why>\"`. (Moving without a reason is for when your island is done or stalled, or has nothing that nobody writes; yours still has: {', '.join(free_work(own, now)[1][:6])}.)"
        if x['state'] == 'done': x['state'], x['last_progress'], x['staffed_t'] = 'open', now, None; log('island_state', id=iid, state='open', why='reopened by a join', agent=aid, reason=why)
        assign(aid, iid, 'join', reason=why, auto=auto)
        return f"ok: you are now in {label(iid)} (from {own or 'none'}). Write and deliver only its sub-goals; `net island` shows it.\n" + island_block(aid, iid, now)
def subsplit(aid, args, now):   # a child island of sub-goals nobody writes
    from . import leases
    title, items = core.one_line(args.get('title')), [x.strip() for x in re.split(r'[,\s]+', str(args.get('items') or '')) if x.strip()]
    if not title or not items: return 'error: net island split "<what it is responsible for>" --items <ids> [--share F] [--parent <island>]'
    with LOCK:
        if not final(): return 'error: the split is not final yet'
        pid = str(args.get('parent') or '').strip() or member(aid); x = isl(pid)
        if not x or (x['state'] != 'open' and pid != 'I0'): return f"error: no open island {pid!r} to split (give --parent <island>)"
        if pid != 'I0' and member(aid) != pid: log('island_split_refused', agent=aid, parent=pid, why='not a member'); return f'error: only members of {pid} split it'
        sg = gwy.subgoals()
        take = [k for k in items if k in x['deliverables'] and not leases.writer(gwy.sub_get(k, sg), now)]
        if not take: log('island_split_refused', agent=aid, parent=pid, why='all written or unknown', items=items); return f"not split: a sub-island can only take deliverables of {pid} that nobody writes now."
        if pid != 'I0' and len(take) == len(x['deliverables']): log('island_split_refused', agent=aid, parent=pid, why='whole island'); return 'not split: a sub-island takes a part of the island, not all of it.'
        osh = max(0.0, x['share'] - sum(y['share'] for y in ISL()['islands'].values() if y['parent'] == pid))
        try: sh = float(args['share']) if args.get('share') not in (None, '') else osh * len(take) / max(1, len(x['deliverables']))
        except ValueError: return 'error: --share must be a number'
        sh = max(1e-4, min(osh, sh)) if osh > 0 else 1e-4
    e = embed.one(btext({'title': title, 'items': take, 'interfaces': args.get('interfaces') or ''}, sg))
    with LOCK:
        for k in take: x['deliverables'].remove(k)
        cid = new_island(pid, {'title': title, 'items': take, 'interfaces': core.one_line(args.get('interfaces')), 'share': sh}, 'split', aid, e, now); reindex()
        return f"ok: sub-island {label(cid)} with {', '.join(take)} (share {sh:.2f}, out of {pid}'s). Agents waiting, dormant or without an island fill it; anyone may join it: `net island join {cid} \"<why>\"`."
