"""The semantic neighbourhood (mechanism 15): each agent has a position computed from its current work (its `net doing` line and what it
touched); positions are clustered every 2 min into local boards. An agent sees the agents near it (NEIGHBORS, on items whose judge is
visible), searches its board first, and `net doing` answers with the closest agents and findings. `--set semantic=0` turns the
neighbourhood off (for an ablation): no positions and no boards; search and the inbox's related pushes keep their vectors."""
import random, time
import numpy as np
from . import core, embed
from .core import LOCK, log, short

K_NB = 4


def init():
    for k, v in (('clusters', {}), ('centroids', []), ('last_cluster', 0.0)): core.S.setdefault(k, v)
    core.command('doing')(cmd_doing)
def on(): return core.on('semantic')
def touch(a, vec):
    if vec is not None and on(): a['touched'].append(vec)
def pos(a):
    if not on(): return None
    parts = [0.5 * a['e_doing']] if a.get('e_doing') is not None else []
    t = [v for v in a['touched'] if v is not None]
    if t: parts.append((0.5 if parts else 1.0) * embed.unit(np.mean(t, axis=0)))
    return embed.unit(sum(parts)) if parts else None


def _recluster():   # k-means over the positions, k in 2..N/2 by the best silhouette
    S = core.S; ids = [i for i, a in S['agents'].items() if pos(a) is not None]
    if len(ids) < 2: S['clusters'] = {i: 0 for i in S['agents']}; S['centroids'] = [pos(S['agents'][i]) for i in ids]; return
    X = np.stack([pos(S['agents'][i]) for i in ids])
    def kmeans(k):
        Cn = [X[0]]
        for _ in range(1, k): Cn.append(X[int(np.argmin(np.max(np.stack([X @ c for c in Cn]), axis=0)))])
        Cn = np.stack(Cn)
        for _ in range(20):
            lab = np.argmax(X @ Cn.T, axis=1); Cn = np.stack([embed.unit(X[lab == j].mean(axis=0)) if (lab == j).any() else Cn[j] for j in range(k)])
        return lab, Cn
    def silhouette(lab):
        D = 1 - X @ X.T; sc = []
        for i in range(len(X)):
            same = D[i][lab == lab[i]]; a = same.sum() / max(1, len(same) - 1)
            b = min((D[i][lab == j].mean() for j in set(lab.tolist()) if j != lab[i]), default=0); sc.append((b - a) / max(a, b) if max(a, b) > 0 else 0)
        return float(np.mean(sc))
    best = None
    for k in range(2, max(2, len(ids) // 2) + 1):
        lab, Cn = kmeans(k)
        if len(set(lab.tolist())) >= 2 and (best is None or silhouette(lab) > best[0]): best = (silhouette(lab), lab, Cn)
    lab, Cn = (best[1], best[2]) if best else kmeans(2)
    S['clusters'] = {i: int(l) for i, l in zip(ids, lab)}; S['centroids'] = list(Cn)
    for i in S['agents']: S['clusters'].setdefault(i, -1)
def maybe_recluster(now):   # (LOCK) every 2 min: the boards and the search's global layer
    from . import info
    if not on() or now - core.S['last_cluster'] <= 120: return
    t0 = time.perf_counter(); _recluster(); dt = time.perf_counter() - t0
    with embed.OLK: embed.OVH['cluster_n'] += 1; embed.OVH['cluster_s'] += dt
    log('recluster', agents=sum(1 for v in core.S['clusters'].values() if v >= 0), k=len(core.S['centroids']), s=round(dt, 4))
    info.update_facts(now); core.S['last_cluster'] = now
def mem_cluster(m):
    Cn = core.S.get('centroids') or []
    return int(np.argmax([float(m['emb'] @ c) for c in Cn])) if Cn and m.get('emb') is not None else (0 if not Cn else -2)
def neighbors(aid, now):   # the K_NB agents closest to aid's position (ties broken per 10 min)
    S = core.S; p = pos(S['agents'][aid]); rng = random.Random(f'{aid}-{int(now // 600)}')
    return [x for _, x in sorted(((embed.cos(p, pos(o)) + 0.05 * rng.random(), x) for x, o in S['agents'].items() if x != aid and o.get('released')), reverse=True)[:K_NB]]
def near_findings(aid, now, n=3):   # the findings other agents used that lie closest to aid's position (its board's view of the global layer)
    from . import info
    p = pos(core.S['agents'][aid]); fs = [info.mem(i) for i in core.S['facts'] if info.mem(i)['author'] != aid and not info.hidden_hypo(info.mem(i))]
    return sorted(fs, key=lambda m: -(embed.cos(p, m['emb']) + 0.1 * info.strength(m, now)))[:n]
def neighbor_lines(nb): S = core.S; return [f"  {x} [C{S['clusters'].get(x, -1)}] · doing: {short(S['agents'][x]['doing'] or '?', 60)}" for x in nb]


def cmd_doing(aid, args):
    from . import gateway as gwy, info
    doing = (args.get('doing') or '').strip()
    if not doing: return 'error: net doing "<what you are doing now, in one line>"'
    e = embed.one(doing); now = core.now()
    with LOCK:
        S = core.S; a = core.agent(aid); a['doing'], a['e_doing'] = doing, e; log('doing', agent=aid, doing=doing)
        if e is None or gwy.task_hidden() or not on(): return 'ok: card updated. (`net search "<words>"` finds findings on demand.)'
        sim = sorted(((embed.cos(e, pos(o)), x) for x, o in S['agents'].items() if x != aid and pos(o) is not None and o['doing']), reverse=True)[:3]
        ms = sorted((m for m in S['mems'] if m['type'] == 'finding' and not m.get('refuted_by') and not info.hidden_hypo(m)), key=lambda m: -embed.cos(e, m['emb']))[:3]
        log('doing_shown', agent=aid, agents=[x for _, x in sim], mems=[m['id'] for m in ms])
        return '\n'.join(['ok: card updated. Right now:', '  closest agents (already occupied): ' + ('; '.join(f"{x} ({s:.2f}): {short(S['agents'][x]['doing'], 70)}" for s, x in sim) or 'none'),
                          '  closest findings: ' + ('; '.join(f"#{m['id']}: {info.summ(m)}" for m in ms) or 'none')])
