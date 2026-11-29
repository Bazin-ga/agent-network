"""Splitting large deliverables (config 'splits'). `net split <item> --file <plan>` (one part per line: "[keep] <share> | <what it
delivers> [| <how it plugs in>]"): by its writer at once (the parts become asks with value conservation, each with its own write lease;
the writer keeps one part and integrates); by anyone else a proposal the writer accepts / edits / rejects with a reason, in effect after
split_wait_s without an answer. The network ASKS the writer for a split at its next decision point when others queue or read on its item
and the item has not progressed for split_idle_s ("or say why it cannot be split": `--no`). A rejection or a "cannot" answer is a
finding on the item that can be refuted (no --attempt): the question opens again. One-file items are split into sub-problems."""
import re
from . import core, embed, gateway as gwy
from .core import LOCK, log, short, one_line, hhmm


def init():
    from . import info
    for k, v in (('splits', []), ('asked', {})): core.S['w'].setdefault(k, v)
    if not core.on('splits'): return
    core.command('split')(cmd_split)
    info.REFUTERS.append(lambda t, sg: ('split_no', int(t)) if t.isdigit() and (info.mem(int(t)) or {}).get('split_no') else None)
    info.TARGETS['split_no'] = Refute


def W(): return core.S['w']
def proposed(k): return any(s['state'] == 'proposed' for s in W()['splits'] if s['item'] == k)
def parse_plan(text):   # -> ([{'share', 'deliver', 'done', 'keep'}], None) or (None, error)
    parts = []
    for ln in str(text or '').splitlines():
        ln = ln.strip().lstrip('-*').strip()
        if not ln or ln.startswith('#'): continue
        keep = bool(re.match(r'(?i)^keep\b', ln)); ln = re.sub(r'(?i)^keep\b[:\s]*', '', ln)
        f = [x.strip() for x in ln.split('|')]
        try: share = float(f[0].rstrip('%')) / (100 if f[0].endswith('%') else 1)
        except ValueError: return None, f"error: each plan line starts with a share, e.g. '0.4 | the tokenizer: tokenize(text) -> tokens' (got: {short(ln, 80)!r})"
        if len(f) < 2 or not f[1]: return None, f'error: say what the part delivers after the share: {short(ln, 80)!r}'
        parts.append({'share': share, 'deliver': one_line(f[1]), 'done': one_line(f[2]) if len(f) > 2 and f[2] else '', 'keep': keep})
    if len(parts) < 2: return None, 'error: a split needs at least two parts (one line each: "[keep] <share> | <what it delivers> [| <how it plugs in>]")'
    if sum(p['keep'] for p in parts) > 1: return None, 'error: mark at most one part "keep" (the part its writer keeps; the writer also integrates)'
    if any(not (0 < p['share'] <= 1) for p in parts) or sum(p['share'] for p in parts) > 1 + 1e-9:
        return None, f"error: shares are 0 < F and add up to at most 1 (value conservation); these add up to {sum(p['share'] for p in parts):.2f}"
    return parts, None
def item_of(raw, sg):   # 'X' -> ('sub', X, g) ; '#12' / '12' -> ('ask', 12, m)
    from . import asks
    raw = str(raw or '').strip()
    if raw.lstrip('#').isdigit(): m = asks.mem(int(raw.lstrip('#'))); return ('ask', int(raw.lstrip('#')), m) if asks.is_ask(m) else (None, raw, None)
    g = gwy.sub_get(raw, sg); return ('sub', raw, g) if g else (None, raw, None)
def item_writer(kind, key, o, now):
    from . import leases
    return leases.writer(o, now) if kind == 'sub' else (o.get('taker') if o and o['status'] == 'taken' else None)
def post_answer(aid, text, sub):   # a finding on the item (the network's own post path)
    from . import info
    out = info.cmd_post(aid, {'type': 'finding', 'text': text, 'sub': sub})
    mm = re.match(r'ok: posted #(\d+)', out or ''); return out, (int(mm.group(1)) if mm else None)
def cmd_split(aid, args):
    from . import asks, islands, leases
    raw = args.get('item')
    if not raw and core.on('islands'): return islands.cmd_propose(aid, args)   # the opening's split of the whole task into islands
    if not raw and core.on('plan'): from . import plan; return plan.cmd_plan(aid, dict(args, op='propose'))   # net12: a plan proposal (= `net plan --file`)
    now = core.now(); acc, rej, no, plan = args.get('accept'), args.get('reject'), args.get('no'), args.get('plan')
    with LOCK:
        sg = gwy.subgoals(); kind, key, o = item_of(raw, sg)
        if kind is None: return gwy.unknown_sub(str(raw), sg) if not str(raw).lstrip('#').isdigit() else f'error: #{raw} is not an ask'
        nm = leases.lease_text(kind, key); wr = item_writer(kind, key, o, now); ik = key if kind == 'sub' else f'#{key}'; sub = key if kind == 'sub' else o['sub']
        if kind == 'sub' and (o.get('state') in gwy.DONE or gwy.sub_value(o) <= 0): return f'error: {key} is done'
        if no is not None:
            if wr != aid: return f'error: only the writer of {nm} answers the split question'
            why = one_line(no)
            if not why: return f'error: say why {nm} cannot be split: net split {raw} --no "<why>"'
        elif acc not in (None, '') or rej not in (None, ''):
            try: i = int(str(acc if acc not in (None, '') else rej).lstrip('#'))
            except ValueError: return 'error: net split <item> --accept <id> | --reject <id> "<why>"'
            sp = next((s for s in W()['splits'] if s['id'] == i and s['item'] == ik), None)
            if not sp: return f'error: no split proposal #{i} for {nm}'
            if wr != aid: return f'error: only the writer of {nm} accepts or rejects a split proposal'
            if sp['state'] != 'proposed': return f"error: split proposal #{i} is {sp['state']}"
            if rej not in (None, ''):
                why = one_line(args.get('text'))
                if not why: return f'error: say why: net split {raw} --reject {i} "<why>"'
        elif plan is None: return 'error: net split <item> --file <plan> | --accept <id> | --reject <id> "<why>" | --no "<why>" (see `net help`)'
        else:
            parts, err = parse_plan(plan)
            if err: return err
            if not wr: return f"error: {nm} has no writer: take it (`net take {raw}`) and split it yourself, so somebody integrates the parts"
            nnew = sum(1 for p in parts if not p['keep']); nlive = len([m for m in asks.live_asks() if m['sub'] == sub])
            if nlive + nnew > asks.SUB_CAP: return f"error: {nm} would have {nlive + nnew} live asks (at most {asks.SUB_CAP} per sub-goal): fewer parts, or close some first"
            if kind == 'ask' and sum(p['share'] for p in parts if not p['keep']) > asks.remaining_share(o) + 1e-9:
                return f"error: the parts of ask #{key} may share at most its remaining {asks.remaining_share(o):.2f}"
    if no is not None:
        out, pid = post_answer(aid, f"{nm} cannot be split: {why}", sub)
        if not pid: return out
        with LOCK:
            m = asks.mem(pid); m['split_no'] = True; W()['asked'][ik] = now; log('split', item=ik, op='no', by=aid, post=pid, why=why[:300])
        return (f"ok: your answer is posted as #{pid} on {nm}; the network asks again in {int(core.C['split_reask_s'] / 60)} min if helpers still wait. "
                "Anyone who disagrees can refute it (`--refutes` with a reason).")
    if acc not in (None, '') or rej not in (None, ''):
        if rej in (None, ''): return effect(sp, aid, now, 'accepted')
        out, pid = post_answer(aid, f"split proposal #{i} for {nm} rejected: {why}", sub)
        if not pid: return out
        with LOCK:
            m = asks.mem(pid); m['split_no'] = True; sp['state'], sp['no_post'], sp['why'] = 'rejected', pid, why
            log('split', id=i, item=sp['item'], op='reject', by=aid, post=pid, why=why[:300])
            core.news(sp['by'], f"SPLIT PROPOSAL #{i} for {nm} rejected by its writer {aid}: {short(why, 140)} (#{pid}; refute it with a reason if it is wrong).")
        return f"ok: split proposal #{i} rejected; your reason is posted as #{pid} (it can be refuted)."
    with LOCK:
        sp = {'id': len(W()['splits']) + 1, 'item': ik, 'by': aid, 't': now, 'parts': parts, 'state': 'writer' if wr == aid else 'proposed', 'deadline': now + (0 if wr == aid else core.C['split_wait_s']), 'writer': wr}
        W()['splits'].append(sp)
        if wr != aid:
            log('split', id=sp['id'], item=ik, op='propose', by=aid, writer=wr, parts=len(parts)); core.agent(aid)['last_contrib'] = now
            core.news(wr, f"SPLIT PROPOSED #{sp['id']} for {nm} by {aid}: " + '; '.join(f"{'(you keep) ' if p['keep'] else ''}{p['share']:.2f} {short(p['deliver'], 60)}" for p in parts)
                      + f" — accept (`net split {raw} --accept {sp['id']}`), write your own plan (`net split {raw} --file <plan>`), or reject with a reason "
                        f"(`net split {raw} --reject {sp['id']} \"<why>\"`); without an answer it takes effect at {hhmm(sp['deadline'])}.")
            return f"ok: split proposal #{sp['id']} for {nm} goes to its writer {wr}; without an answer it takes effect at {hhmm(sp['deadline'])} (the parts become asks; you may take one)."
    return effect(sp, aid, now, 'writer')
def effect(sp, by, now, how):   # the parts become asks (author = the item's writer, who integrates); helpers are told
    from . import asks, info, leases, readers
    key = sp['item']; parts = [p for p in sp['parts'] if not p['keep']]
    with LOCK:
        sg = gwy.subgoals(); kind, k2, o = item_of(key, sg)
        if kind is None: return f'error: {key} is gone'
        wr = item_writer(kind, k2, o, now) or sp.get('writer') or by; sub = k2 if kind == 'sub' else o['sub']
    texts = [' — '.join(x for x in (p['deliver'], p['done']) if x) for p in parts]
    try: embs = embed.embed(texts) if texts else []
    except Exception as e:
        embs = [None] * len(texts)
        with LOCK: log('error', where='split_embed', err=f'{type(e).__name__}: {e}'[:300])
    with LOCK:
        if sp['state'] not in ('proposed', 'writer'): return f"error: split #{sp['id']} is {sp['state']}"
        ids = []
        for p, e in zip(parts, embs):
            m = info.add_mem(wr, 'ask', p['deliver'], now, e, done=p['done'] or f"deliver it as {key}'s split #{sp['id']} says", why=f"part of {key}'s split #{sp['id']}",
                             sub=sub, parent=(k2 if kind == 'ask' else None), share=p['share'], blocking=False, status='open', taker=None, lease_t=None, open_t=now,
                             metoo=[], part_of=sp['id'], split_item=key)
            ids.append(m['id'])
        sp['state'], sp['asks'], sp['effect_t'], sp['how'] = 'effect', ids, now, how
        keep = next((p for p in sp['parts'] if p['keep']), None)
        log('split', id=sp['id'], item=key, op='effect', how=how, by=sp['by'], writer=wr, parts=len(sp['parts']), asks=ids, shares=[p['share'] for p in sp['parts']])
        helpers = {x['agent'] for x in W()['q'].get(key, [])} | ({r['agent'] for r in readers.live(key, now=now)} if kind == 'sub' else set())
        line = f"{leases.name(key)} IS SPLIT (#{sp['id']}): parts " + '; '.join(f"#{i} {short(p['deliver'], 60)} (share {p['share']:.2f})" for i, p in zip(ids, parts)) + ' are open: `net take <id>`.'
        for x in helpers - {wr}: core.news(x, line)
        if sp['by'] != wr: core.news(sp['by'], f"YOUR SPLIT PROPOSAL #{sp['id']} took effect ({how}): " + line)
        if how != 'writer' and wr:
            core.news(wr, f"SPLIT #{sp['id']} of {leases.name(key)} took effect ({how}): parts {', '.join('#' + str(i) for i in ids)} are asks others can take; "
                          + (f"you keep '{short(keep['deliver'], 80)}' and integrate." if keep else 'you integrate.'))
        W()['asked'][key] = now
    return (f"ok: {leases.name(key)} is split (#{sp['id']}): parts " + ', '.join(f"#{i}" for i in ids) + " are asks others can take (each with its own lease)"
            + (f"; you keep '{short(keep['deliver'], 80)}' and integrate" if keep and wr == by else '') + '. Their answers reach you under ANSWERS.')
def tick(now, sg):   # (LOCK) the network asks writers for a split; proposals not answered in time are due -> [proposal]
    from . import asks, leases, readers
    st = W()
    for g in sg:
        k = g['item']; wr = leases.writer(g, now)
        if not wr: continue
        rec = st['wr'].get(k) or {}; helpers = len(st['q'].get(k, [])) + len(readers.live(k, now=now))
        idle = now - max(readers.last_prog(k), rec.get('since') or now)
        if helpers and idle >= core.C['split_idle_s'] and now - st['asked'].get(k, 0) >= core.C['split_reask_s'] \
                and not any(m.get('split_item') == k for m in asks.live_asks()) and not proposed(k):
            st['asked'][k] = now
            q = [x['agent'] for x in st['q'].get(k, [])]; rd = [r['agent'] for r in readers.live(k, now=now)]
            core.news(wr, f"SPLIT REQUESTED: {helpers} agent(s) are waiting to help on {k} (" + '; '.join(x for x in (f"queued: {', '.join(q)}" if q else '', f"reading: {', '.join(rd)}" if rd else '') if x)
                          + f") and {k} has not progressed for {int(idle / 60)} min. Split it into parts others can take (`net split {k} --file <plan>`: one part per "
                          "line '[keep] <share> | <what it delivers> | <how it plugs in>'; if it is one file that cannot be divided, split it into sub-problems: a "
                          f"faster kernel for one piece, a benchmark, a test set, delivered to you), or say why it cannot be split (`net split {k} --no \"<why>\"`).")
            log('split', item=k, op='request', writer=wr, helpers=helpers, queued=q, readers=rd, idle_min=round(idle / 60, 1))
    return [sp for sp in st['splits'] if sp['state'] == 'proposed' and now >= sp['deadline'] and sp.get('writer')]
def item_lines(k):   # (LOCK) the item's split proposals / parts, for its views
    from . import asks
    L = []
    for s in [s for s in W()['splits'] if s['item'] == k and s['state'] in ('proposed', 'effect')][-2:]:
        if s['state'] == 'proposed': L.append(f"  split proposal #{s['id']} by {s['by']} (takes effect at {hhmm(s['deadline'])} without an answer)")
        else: L.append(f"  split #{s['id']}: parts " + ', '.join(f"#{i} {m['status']}" + (f" by {m['taker']}" if m.get('taker') else '') for i, m in ((i, asks.mem(i)) for i in s.get('asks', [])) if m))
    return L


class Refute:   # refuting an answer to the split question (a rejection or "cannot be split") opens the question again
    @staticmethod
    def sub(i): from . import asks; return (asks.mem(i) or {}).get('sub')
    @staticmethod
    def apply(aid, m, ids, ctx):
        from . import asks, leases
        now = core.now(); extra = []
        with LOCK:
            for i in ids:
                r = asks.mem(i); r['refuted_by'] = m['id']; m['refutes'] = i
                sp = next((s for s in W()['splits'] if s.get('no_post') == i), None)
                k = r.get('sub'); wr = leases.writer(gwy.sub_get(k, gwy.subgoals())) if k else None
                W()['asked'].pop(k, None)
                if sp and sp['state'] == 'rejected':
                    sp['state'], sp['deadline'] = 'proposed', now + core.C['split_wait_s']; log('split', id=sp['id'], item=k, op='reopened', by=aid, post=m['id'])
                log('split', item=k, op='refuted', by=aid, post=m['id'], answer=i)
                if wr: core.news(wr, f"SPLIT QUESTION OPEN AGAIN on {k}: {aid} refuted your answer #{i}: '{short(m['text'], 140)}'. Split {k} (`net split {k} "
                                     f"--file <plan>`) or answer again (`net split {k} --no \"<why>\"`)" + (f"; proposal #{sp['id']} takes effect at {hhmm(sp['deadline'])} without an answer" if sp else '') + '.')
                extra.append(f"#{i} (an answer to the split question of {k}) is refuted: the question is open again for its writer.")
        return ' '.join(extra)
