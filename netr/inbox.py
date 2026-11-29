"""The inbox (mechanism 4): what concerns an agent directly reaches it with its next tool call (the launcher's PostToolUse hook runs
`net inbox --hook`; each line once). Pushed: corrections and answers, planner-seat marks on its item, requests naming it, a claim released
because it looked stuck, and RELATED news: a new finding close to the item someone holds or to what someone is doing (the closest rel_top,
cosine >= rel_sim), the closest recent findings when it takes an item, the holders of items close to an item it takes or delivers.
Events: inbox_push {agent, kind, key}, inbox_read {agent, n, via}, related {what, id, item, holder, sim[, via]}."""
from . import core, embed
from .core import LOCK, log, short

SEEN_MAX, TEXT_MAX = 500, 400


def init(): core.S.setdefault('inbox', {}); core.command('inbox')(cmd_inbox)
def push(aid, kind, text, key=None):   # (LOCK) one line for aid's inbox, once (key) -> pushed?
    if not aid or '@' in str(aid): return False
    B = core.S['inbox'].setdefault(aid, {'q': [], 'seen': []}); k = str(key or f'{kind}:{text[:80]}')
    if k in B['seen']: return False
    B['seen'].append(k); del B['seen'][:-SEEN_MAX]
    B['q'].append({'t': round(core.now(), 2), 'kind': kind, 'text': short(text, TEXT_MAX)}); log('inbox_push', agent=aid, kind=kind, key=k[:120]); return True
def cmd_inbox(aid, args):
    hook = bool(args.get('hook'))
    with LOCK:
        B = core.S['inbox'].get(aid); q = B['q'] if B else []
        if not q: return '' if hook else 'ok: your inbox is empty.'
        log('inbox_read', agent=aid, n=len(q), via='hook' if hook else 'net'); B['q'] = []
        return 'NETWORK INBOX (news for you; each line is shown once):\n' + '\n'.join(f"- {x['text']}" for x in q)


def held_vecs(exclude=None):   # (outside LOCK) {item id: vector} of the items others hold on judge-hidden goals
    from . import board, gateway as gwy
    with LOCK: ms = [(x['id'], x['text']) for x in board.live_asks() if x['status'] == 'taken' and x.get('taker') != exclude and gwy.hidden_key(x['sub'])]
    if not ms: return {}
    try: vs = embed.embed([t for _, t in ms])
    except Exception: return {}
    return {i: v for (i, _), v in zip(ms, vs) if v is not None}
def finding_related(aid, m, vec, pre):   # (LOCK) a new finding: the holders and doing cards closest to it hear of it
    from . import board
    if vec is None: return
    cand = [(embed.cos(vec, v), 'item', x) for x, v in ((board.mem(i), v) for i, v in pre.items()) if x and x['status'] == 'taken' and x.get('taker') not in (None, aid)]
    cand += [(embed.cos(vec, a['e_doing']), 'doing', b) for b in core.online_agents() for a in [core.agent(b)] if b != aid and a.get('e_doing') is not None and a.get('doing')]
    seen, n = set(), 0
    for sim, kind, x in sorted(cand, key=lambda c: -c[0]):
        who = x['taker'] if kind == 'item' else x
        if sim < core.C['rel_sim'] or n >= core.C['rel_top']: break
        if who in seen: continue
        seen.add(who); n += 1
        what = f"your item #{x['id']} («{short(x['text'], 50)}»)" if kind == 'item' else f"what you are doing («{short(core.agent(who)['doing'], 50)}»)"
        if push(who, 'finding', f"finding #{m['id']} by {aid} may bear on {what}: «{short(m['text'], 150)}» (`net show {m['id']}`).", key=f"rel:{m['id']}:{who}"):
            log('related', what='finding', id=m['id'], item=x['id'] if kind == 'item' else None, holder=who, sim=round(sim, 3), via=kind)
def take_related(aid, m, vec, now, pre):   # (LOCK) aid takes item m: the 2 closest findings of the last hour; the holders of close items -> a note
    from . import board, info
    if vec is None: return ''
    fs = [x for x in core.S['mems'] if x.get('type') == 'finding' and x['author'] != aid and now - x['t'] <= 3600 and x.get('emb') is not None and not info.hidden_hypo(x)]
    near = [(s, x) for s, x in sorted(((embed.cos(vec, x['emb']), x) for x in fs), key=lambda sx: -sx[0])[:2] if s >= core.C['rel_sim']]
    if near:
        push(aid, 'finding', f"findings that may bear on #{m['id']}, which you took: " + '; '.join(f"#{x['id']} by {x['author']} «{short(x['text'], 90)}»" for _, x in near)
             + ' (`net show <id>`).', key=f"reltake:{m['id']}:{aid}:{round(now)}")
        for s, x in near: log('related', what='take', id=x['id'], item=m['id'], holder=aid, sim=round(s, 3))
    return claim_related(aid, m, vec, pre, took=True)
def claim_related(aid, m, vec, pre, took=False):   # (LOCK) items others hold close to the one aid claims: they hear of it, aid gets a note
    from . import board
    out = []
    xs = [(x, embed.cos(vec, v)) for x, v in ((board.mem(i), v) for i, v in pre.items()) if x and x['status'] == 'taken' and x.get('taker') not in (None, aid)]
    for x, sim in sorted((xs_ for xs_ in xs if xs_[1] >= core.C['rel_sim']), key=lambda xs_: -xs_[1])[:2]:
        push(x['taker'], 'claim', f"{aid} {'took' if took else 'claimed a new item'} #{m['id']} «{short(m['text'], 70)}», which looks close to your #{x['id']} «{short(x['text'], 50)}»: "
             "agree who does what (`net ask`), or split the work.", key=f"relclaim:{m['id']}:{x['id']}")
        log('related', what='take' if took else 'claim', id=m['id'], item=x['id'], holder=x['taker'], sim=round(sim, 3))
        out.append(f"#{x['id']} «{short(x['text'], 50)}» held by {x['taker']}")
    return (' Note: it looks close to ' + '; '.join(out) + ': agree who does what (`net ask`), or join there instead (`net drop` this one).') if out else ''
def landed(aid, m, now):   # (LOCK) aid's delivery on item m was accepted: the holders of close items (cached vectors only) hear it landed
    from . import board
    v = m.get('emb') if m.get('emb') is not None else embed.cached(m['text'])
    if v is None: return
    near = []
    for x in board.live_asks():
        if x['status'] == 'taken' and x.get('taker') not in (None, aid) and x['id'] != m['id']:
            xv = x.get('emb') if x.get('emb') is not None else embed.cached(x['text'])
            if xv is not None and embed.cos(v, xv) >= core.C['rel_sim']: near.append((embed.cos(v, xv), x))
    for s, x in sorted(near, key=lambda sx: -sx[0])[:3]:
        if push(x['taker'], 'landed', f"{aid}'s delivery on #{m['id']} «{short(m['text'], 60)}» was accepted and looks close to your #{x['id']} «{short(x['text'], 50)}»: "
                f"fetch main and check; drop yours (`net drop {x['id']}`) or merge if it is done.", key=f"landedrel:{m['id']}:{x['id']}:{round(now)}"):
            log('related', what='landed', id=m['id'], item=x['id'], holder=x['taker'], sim=round(s, 3))
