"""The semantic neighbourhood (config 'semantic'): each agent's position (its `net doing` direction and what it touched), local
boards (clusters of positions; the board-limited `net search` and the CORRECTIONS of a board), NEIGHBORS, and the `net doing` answer
(the most similar agents, the most relevant findings and tools, corrections on the board of that direction). Off: no vectors, no
boards, no NEIGHBORS; `net doing` only updates the card."""
import random, time
import numpy as np
from . import core, embed
from .core import LOCK, log, short

K_NB, NB_DOING_MAX = 4, 60


def init():
    for k, v in (('clusters', {}), ('centroids', []), ('last_cluster', 0.0), ('first_doing', {}), ('edges', {})): core.S.setdefault(k, v)
    core.command('doing')(cmd_doing)


def touch(a, vec):
    if vec is not None: a['touched'].append(vec)
def pos(a):
    parts = []
    if a.get('e_doing') is not None: parts.append(0.5 * a['e_doing'])
    t = [v for v in a['touched'] if v is not None]
    if t: parts.append((0.5 if parts else 1.0) * embed.unit(np.mean(t, axis=0)))
    return embed.unit(sum(parts)) if parts else None
def offer_vec(a):
    own = [m['emb'] for m in core.S['mems'] if m['author'] == a['id'] and m['emb'] is not None][-10:]
    parts = ([a['e_offer']] if a.get('e_offer') is not None else []) + ([embed.unit(np.mean(own, axis=0))] if own else [])
    return embed.unit(sum(parts)) if parts else None
def decay(t, now): from .info import decay as d; return d(t, now)
def edge_w(x, y, now): return sum(decay(t, now) for t in core.S['edges'].get(tuple(sorted((x, y))), []))
def add_edge(x, y, now):
    if x != y: core.S['edges'].setdefault(tuple(sorted((x, y))), []).append(now)


def _recluster():
    S = core.S; ids = [i for i, a in S['agents'].items() if pos(a) is not None]
    if len(ids) < 2: S['clusters'] = {i: 0 for i in S['agents']}; S['centroids'] = [pos(S['agents'][i]) for i in ids]; return
    X = np.stack([pos(S['agents'][i]) for i in ids])
    def kmeans(k):
        Cn = [X[0]]
        for _ in range(1, k): Cn.append(X[int(np.argmin(np.max(np.stack([X @ c for c in Cn]), axis=0)))])
        Cn = np.stack(Cn)
        for _ in range(20):
            lab = np.argmax(X @ Cn.T, axis=1)
            Cn = np.stack([embed.unit(X[lab == j].mean(axis=0)) if (lab == j).any() else Cn[j] for j in range(k)])
        return lab, Cn
    def silhouette(lab):
        D = 1 - X @ X.T; sc = []
        for i in range(len(X)):
            same = D[i][lab == lab[i]]; a = same.sum() / max(1, len(same) - 1)
            b = min((D[i][lab == j].mean() for j in set(lab.tolist()) if j != lab[i]), default=0)
            sc.append((b - a) / max(a, b) if max(a, b) > 0 else 0)
        return float(np.mean(sc))
    best = None   # the k in 2..N/2 with the highest silhouette
    for k in range(2, max(2, len(ids) // 2) + 1):
        lab, Cn = kmeans(k)
        if len(set(lab.tolist())) < 2: continue
        sil = silhouette(lab)
        if best is None or sil > best[0]: best = (sil, lab, Cn)
    lab, Cn = (best[1], best[2]) if best else kmeans(2)
    S['clusters'] = {i: int(l) for i, l in zip(ids, lab)}; S['centroids'] = list(Cn); S['k'] = len(Cn)
    for i in S['agents']: S['clusters'].setdefault(i, -1)
def maybe_recluster(now):   # (LOCK) every 2 min: boards and the global layer
    from . import info
    if now - core.S['last_cluster'] <= 120: return
    if core.on('semantic'):
        t0, c0 = time.perf_counter(), time.thread_time(); _recluster(); dt, dc = time.perf_counter() - t0, time.thread_time() - c0
        with embed.OLK: embed.OVH['cluster_n'] += 1; embed.OVH['cluster_s'] += dt; embed.OVH['cluster_cpu_s'] += dc
        log('recluster', agents=sum(1 for v in core.S['clusters'].values() if v >= 0), k=core.S.get('k'), s=round(dt, 4), cpu_s=round(dc, 4))
    info.update_facts(now); core.S['last_cluster'] = now
def mem_cluster(m):
    C = core.S.get('centroids') or []
    return int(np.argmax([float(m['emb'] @ c) for c in C])) if C and m.get('emb') is not None else (0 if not C else -2)
def neighbors(aid, now):
    if not core.on('semantic'): return []
    S = core.S; me = S['agents'][aid]; p, n = pos(me), me.get('e_need'); rng = random.Random(f'{aid}-{int(now // 600)}')
    sc = []
    for x, o in S['agents'].items():
        if x == aid: continue
        ew = edge_w(aid, x, now)
        sc.append((0.4 * embed.cos(p, pos(o)) + 0.3 * embed.cos(n, offer_vec(o)) + 0.2 * ew / (1 + ew) + 0.1 * rng.random(), x))
    return [x for _, x in sorted(sc, reverse=True)[:K_NB]]
def neighbor_lines(aid, nb):
    S = core.S
    return [f"  {x} [C{S['clusters'].get(x, -1)}] best {core.fmt_c(S['agents'][x]['best'])} · doing: {short(S['agents'][x]['doing'] or '?', NB_DOING_MAX)}" for x in nb]


def cmd_doing(aid, args):
    from . import info
    doing, need, offer = (args.get('doing') or '').strip(), (args.get('need') or '').strip(), (args.get('offer') or '').strip()
    es = embed.embed([t for t in (doing, need, offer) if t])
    now = core.now()
    with LOCK:
        S = core.S; a = core.agent(aid); it = iter(es); first = aid not in S['first_doing']
        if doing: a['doing'], a['e_doing'] = doing, next(it)
        if need: a['need'], a['e_need'] = need, next(it)
        if offer: a['offer'], a['e_offer'] = offer, next(it)
        if not doing: return 'ok: card updated.'
        if first: S['first_doing'][aid] = (now, a['e_doing'])
        log('doing', agent=aid, doing=doing, need=need, offer=offer, first=first)
        if a['e_doing'] is None: return 'ok: card updated.'
        out = ['ok: card updated. Right now:']
        sim = sorted(((embed.cos(a['e_doing'], pos(o)), x) for x, o in S['agents'].items() if x != aid and pos(o) is not None and o['doing']), reverse=True)[:3]
        out.append('  most similar agents (already occupied): ' + ('; '.join(f"{x} ({s:.2f}): {short(S['agents'][x]['doing'], 70)}" for s, x in sim) or 'none'))
        ms = sorted((m for m in S['mems'] if m['type'] == 'finding' and not m.get('refuted_by')), key=lambda m: -embed.cos(a['e_doing'], m['emb']))[:3]
        out.append('  most relevant memories: ' + ('; '.join(f"#{m['id']} {m['type']}: {info.summ(m)}" for m in ms) or 'none'))
        tn = info.tools_near(a['e_doing'], now, 3); cs = []
        out.append('  relevant tools: ' + ('; '.join(info.tool_line(t, now) for t in tn) or 'none'))
        if S['centroids']:
            dc = int(np.argmax([float(a['e_doing'] @ c) for c in S['centroids']]))
            cs = [x for x in S['mems'] if x.get('refutes') and info.refuted_item(x) is not None and mem_cluster(info.refuted_item(x)) == dc][-2:]
            if cs: out.append('  corrections on the board of this direction: ' + '; '.join(f"#{x['id']} refutes #{x['refutes']}: {info.summ(x)}" for x in cs))
        log('doing_shown', agent=aid, agents=[x for _, x in sim], mems=[m['id'] for m in ms], tools=[t['id'] for t in tn], corr=[x['id'] for x in cs])
        return '\n'.join(out)
