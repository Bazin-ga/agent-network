"""`net view`: the checkpoint digest. Fixed sections, empty ones omitted, capped at 2,500 chars (SUB-GOAL FILE blocks and the ISLAND
block excluded; over the cap lines are dropped NEIGHBORS beyond 2 -> SUB-GOALS beyond 3 -> GENERAL TIPS beyond 1 -> TOOLS beyond 1 ->
GLOBAL FINDINGS beyond 1). Each section comes from the module that owns it; this module only assembles them."""
import collections, re, time
from . import core, gateway as gwy
from .core import LOCK, log, short, cut, ago

VIEW_MAX, N_SG = 2500, 6
DROP_ORDER = (('NEIGHBORS', 2), ('SUB-GOALS', 3), ('GENERAL TIPS', 1), ('TOOLS', 1), ('GLOBAL FINDINGS', 1))


def init(): core.command('view')(cmd_view); core.command('help')(cmd_help)
def cmd_help(aid, args):   # the lines `net help` adds for the optional mechanisms of this run (islands; net12's plan / keep); lookfirst: a block printed first
    from . import islands, plan, staffing
    out = islands.HELP if core.on('islands') else plan.HELP if core.on('plan') or core.on('renew') else ''
    return staffing.LOOK_HELP + out if core.on('lookfirst') else out
def cmd_view(aid, args):
    with LOCK: return view(aid, core.now())


def you_lines(aid, now, sg, excess):   # (LOCK) under YOU: what aid writes / reads / queues for, its news, its starting point or offer
    from . import leases, readers, staffing
    L = []; mine = leases.lease_of(aid, sg, now); C = core.C
    if mine and mine[0] == 'sub':
        k = mine[1]; g = gwy.sub_get(k, sg); rd = readers.live(k, now=now); q = leases.q_order(k); P = readers.undecided(k)
        L.append(f"YOU WRITE {k} ({leases.until_text(g, now)})" + (' · readers: ' + ', '.join(f"{r['agent']} ({r['role']})" for r in rd) if rd else '')
                 + (f" · queue: {', '.join(x['agent'] for x in q)}" if q else '') + (f" · {len(P)} proposal(s) to decide" if P else '') + f" · `net release {k} \"<note>\"` gives it back")
    rr = readers.live(agent=aid, now=now)
    for r in rr:
        dl = {'verify': f"`net verify {r['item']} --done \"<what the cases check>\"` (cases in {readers.case_folder(aid, r['item'])}/)",
              'probe': f"`net probe {r['item']} --done \"<what you found>\"`", 'propose': f"`net propose {r['item']} --files <public paths> \"<what it changes>\"`"}[r['role']]
        L.append(f"YOU READ {r['item']}: {r['role']} (until {core.hhmm(r['lease_t'] + C['role_lease_s'])}; `{readers.ROLE_CMD[r['role']].format(k=r['item'])}` renews) · deliver: {dl}")
    qk = leases.queued_at(aid)
    if qk and not mine:
        order = [x['agent'] for x in leases.q_order(qk)]
        L.append(f"YOU ARE QUEUED for {leases.name(qk)}: #{order.index(aid) + 1} of {len(order)} (`net queue --leave` leaves)")
    L += core.pop_news(aid, 'view')
    d = core.S['deal'].get(aid)
    if mine and mine[0] == 'sub' and d and d.get('taken') and d['site'] in ('release', 'moved') and d['key'] == mine[1] and staffing.stands(aid, d, now):
        why = ('at release so that agents who start together write different items' if d['site'] == 'release' else
               'when the network moved you: nobody had tried it yet')   # 'moved': net12's RENEW OR MOVE
        L.append(f"STARTING POINT: you write {mine[1]} (taken for you {why}) — {staffing.START}." + staffing.look_hint(mine[1]))
        d['shown'] += 1
        if d['shown'] == 1: log('deal_shown', agent=aid, site='release', item=d['key'], via='view', taken=True)
    if not mine and not rr and not qk and not excess: L += staffing.offer_lines(aid, now, sg)
    return L


def view(aid, now):   # (LOCK)
    from . import asks, checks, files, info, islands, leases, pub, readers, semantic, staffing
    t0v = time.perf_counter(); S, C = core.S, core.C
    semantic.maybe_recluster(now)
    me = core.agent(aid); me['views'] += 1; cl = S['clusters'].get(aid, -1)
    sg = gwy.subgoals()
    if sg: files.note_pilots(sg); asks.tick(now, sg)
    mysub = leases.sub_of(aid, sg, now) if sg else None
    mine = [g for g in sg if g['item'] == mysub]
    sec = collections.OrderedDict()
    you = [f"YOU: best {core.fmt_c(me['best'])} after {me['evals']} evals · board C{cl}" + (f" · island {islands.member(aid) or 'none'}" if core.on('islands') else '')
           + f" · doing: {short(me['doing'] or '(not set — use net doing)', 110)}"]
    held = asks.held(aid); cands, st, on = ([], None, core.online_agents())
    if sg: cands, st, on = staffing.excess(sg, now)
    if held:
        hl = leases.item_lines(f"#{held['id']}", {'item': f"#{held['id']}", 'ask': True}, now, aid) if core.on('leases') else []
        you.append(f"YOU WRITE ask #{held['id']} (lease {max(0, int((asks.lease_s() - (now - held['lease_t'])) / 60))}m left; `net take {held['id']}` renews): {info.summ(held)} — done: "
                   f"{cut(held['done'], asks.DONE_MAX)} · deliver with `net post finding \"...\" --resolves {held['id']}` (--attach / --files what you made)" + (' · ' + ' · '.join(x.strip() for x in hl) if hl else ''))
    if me.get('woken'):
        you.append(f"WOKEN: you were dormant and were woken {int((now - me['woken']) / 60)} min ago because there is more useful work than agents online."); me['woken'] = None
    rl = []
    if core.on('renew'): from . import renew; rl = renew.you_lines(aid, now)    # net12: a DUE lease (its news line is taken out before the news is shown)
    you += (islands.you_lines(aid, now) if core.on('islands') else []) + (you_lines(aid, now, sg, aid in cands) if sg else [])
    if core.on('plan'): from . import plan; you += plan.you_lines(aid, now)      # net12: the PLAN line (planners: their plan; writers: their block)
    you += rl
    dormant = False
    if aid in cands:
        you.append(f"DORMANCY SUGGESTED: {len(on)} agents are online for {st['useful']} useful slot(s) ({staffing.useful_what(st)}), and you hold "
                   "nothing. If you agree: post what you learned, run `net sleep` and end your turn; your slot is kept and you are woken when "
                   "useful work appears. You decide.")
        me['suggested_t'] = now; dormant = True; log('sleep_suggested', agent=aid, online=len(on), useful=st['useful'])
    blocks, fshown, inblock = [], [], set()
    sent = {k: (txt, v, dr, ps) for k, txt, v, dr, ps in files.deliver(aid, now, 'view', sg)}
    for g in mine:
        if g['item'] in sent:
            txt, v, dr, ps = sent[g['item']]; blocks.append(txt); fshown.append((g['item'], v, 'block')); inblock |= ps
            log('file_shown', agent=aid, sub=g['item'], version=v, chars=len(txt), dropped=dr)
        else:
            d = files.dossier(g['item']); blocks.append('\n'.join(files.stub(aid, g, now, sg) + leases.block_lines(aid, g, now))); fshown.append((g['item'], d['v'] if d else 0, 'stub'))
    if core.on('islands'): blocks += islands.view_blocks(aid, now)
    corr = [m for m in S['mems'] if m.get('refutes') and info.concerns(m, aid, cl)][-info.N_CORR:]
    viapub = pub.view_marks(aid, corr)
    sec['CORRECTIONS'] = ['CORRECTIONS (you used or depend on what was refuted, or it was on your board):',
                          [f"  #{m['id']} by {m['author']} refutes #{m['refutes']}: {info.summ(m)}" + (' [you used its linked public files]' if m['id'] in viapub else '') for m in corr]]
    pend = [n for n in me.get('notices', []) if not n['shown']][:info.N_ANS]
    k_ = info.N_ANS - len(pend); ans = [m for m in S['mems'] if m.get('resolves_ids') and info.answered(m, aid)][-k_:] if k_ > 0 else []
    for n in pend: n['shown'] = True
    sec['ANSWERS'] = ['ANSWERS (an item you posted, used or took was resolved):',
                      [f"  {n['text']}" for n in pend] + [f"  #{m['id']} by {m['author']} resolves {', '.join('#' + str(i) for i in m['resolves_ids'])}: {info.summ(m)}" for m in ans]]
    al = asks.for_agent(aid, now, sg, skip_subs=[mysub] if mysub else [])[:asks.N_ASKS]
    own = [m for m in asks.live_asks() if m['author'] == aid]
    sec['ASKS'] = ['ASKS (open items, parts of splits among them: `net take <id>` makes one your write lease; deliver with --resolves <id>):',
                   ['  ' + asks.line(m, now, sg) for m in al]
                   + (['  your asks: ' + '; '.join(f"#{m['id']} taken by {m['taker']}" if m['status'] == 'taken' else
                                                   f"#{m['id']} open, expires in {max(0, int((asks.expire_s() - (now - m['open_t'])) / 60))}m" for m in own)] if own else [])]
    tips = sorted((m for m in S['mems'] if m.get('general') and m['author'] != aid and not m.get('refuted_by') and now - m['t'] < C['general_s']), key=lambda m: -m['t'])[:info.N_TIPS]
    sec['GENERAL TIPS'] = ['GENERAL TIPS (last 30 min):', [f"  #{m['id']} by {m['author']} {ago(m['t'], now)}: {info.summ(m)}" for m in tips]]
    rows_free, rows_w = [], []
    if sg:
        done = [g for g in sg if g['state'] in gwy.DONE]
        wait = [g for g in sg if not leases.writer(g, now) and g['state'] not in gwy.DONE and staffing.stalled(g['item']) and not staffing.retry_open(g['item'], now)]
        for v, kind, k, g in staffing.items(sg, now, aid):
            if kind != 'sub' or k == mysub or (core.on('islands') and not islands.allowed(aid, k)): continue
            wr = leases.writer(g, now)
            if not wr: rows_free.append((k, v, g))
            elif wr != aid and len(readers.live(k, now=now)) < C['reader_cap'] and readers.open_roles(k, g, now): rows_w.append((k, v, g))
        nfree = len(st['free']); nw = len(st['wsub']); rl = readers.live(agent=aid, now=now)
        you_s = (f"you write {mysub}" if mysub else f"you write ask #{held['id']}" if held else ('you read ' + ', '.join(r['item'] for r in rl)) if rl else 'you write nothing')
        wl = ['  ' + short('stalled, waiting for a retry slot: ' + ', '.join(f"{g['item']} (in {staffing.retry_in(g['item'], now)} min)" for g in wait[:8]), 98)] if wait else []
        nf = min(len(rows_free), max(2, N_SG - len(wl) - min(3, len(rows_w)))); nwr = max(0, N_SG - len(wl) - nf)
        sec['SUB-GOALS'] = [short(f"SUB-GOALS: {nfree} free, {nw} written ({st['readers']} readers, {leases.queued_total()} queued), {len(done)} done | " + you_s, 120),
                            [leases.sub_row(g, now, aid) for _, _, g in rows_free[:nf]] + [leases.sub_row(g, now, aid) for _, _, g in rows_w[:nwr]] + wl]
        us = (staffing.useful_text(st) if st.get('tight') or st.get('work') else
              f"{nfree + len(st['free_asks'])} free item(s) + {nw + len(st['wask'])} writer(s) + {sum(st['slots'].values())} reader slot(s) = {st['useful']}")
        sec['NETWORK SIZE'] = [f"NETWORK SIZE: {len(on)} of {core.A.count} slots online, {sum(1 for a in S['agents'].values() if a.get('sleeping'))} dormant · useful slots: "
                               f"{us} ({len(wait)} sub-goals stalled after {staffing.stall_text()})", []]
    nb = semantic.neighbors(aid, now)
    sec['NEIGHBORS'] = ['NEIGHBORS:', semantic.neighbor_lines(aid, nb)]
    tipids = {m['id'] for m in tips} | inblock; p = semantic.pos(me)
    from .embed import cos
    fs = sorted((info.mem(i) for i in S['facts'] if i not in tipids), key=lambda m: -(cos(p, m['emb']) + 0.1 * info.strength(m, now)))[:info.K_FACTS]
    sec['GLOBAL FINDINGS'] = [f"GLOBAL FINDINGS (closest to your work of the {len(S['facts'])} that other agents used; `net search` finds more):",
                              [f"  #{m['id']} s={info.strength(m, now):.1f} {m['author']}: {info.summ(m)}" for m in fs]]
    tl = info.tools_near(p, now, info.N_TOOLS)
    sec['TOOLS'] = ['TOOLS (`net tool get <id>`):', ['  ' + info.tool_line(t, now) for t in tl]]
    bc = checks.view_lines(aid, now)
    if bc: sec['BLIND CHECKS'] = [bc[0], bc[1:]]
    head = [f'== net view · {aid} · run minute {int((now - core.T0) / 60)} =='] + you
    def body(): return [l for nm, (h, es) in sec.items() if es or nm in ('NETWORK SIZE', 'BLIND CHECKS') for l in [h] + es]
    def size(): return len('\n'.join(head + body()))
    dropped = collections.Counter()
    for nm, keep in DROP_ORDER:
        while size() > VIEW_MAX and nm in sec and len(sec[nm][1]) > keep: sec[nm][1].pop(); dropped[nm] += 1
    lines = head + blocks + body(); chars = size()
    shown = lambda nm: [int(re.match(r'\s*(?:ask )?#(\d+)', l).group(1)) for l in sec.get(nm, [None, []])[1] if re.match(r'\s*(?:ask )?#(\d+)', l)]
    log('view', agent=aid, neighbors=nb[:len(sec['NEIGHBORS'][1])], cluster=cl, tools=[t['id'] for t in tl][:len(sec['TOOLS'][1])], facts=shown('GLOBAL FINDINGS'),
        corr=[m['id'] for m in corr], answers=[m['id'] for m in ans], notices=[n['ask'] for n in pend], asks=[m['id'] for m in al], own_asks=[m['id'] for m in own],
        tips=shown('GENERAL TIPS'), took=held['id'] if held else None, dormancy=dormant, files=fshown, chars=chars, file_chars=sum(len(b) + 1 for b in blocks),
        file_blocks=sum(1 for f in fshown if f[2] == 'block'), dropped=dict(dropped), writes=mysub, reads=[r['item'] for r in readers.live(agent=aid, now=now)],
        queued=leases.queued_at(aid), sg_free=[k for k, _, _ in rows_free[:6]], sg_written=[k for k, _, _ in rows_w[:6]], useful=st['useful'] if st else None,
        online=len(on), island=islands.member(aid) if core.on('islands') else None, ms=round((time.perf_counter() - t0v) * 1000, 2))
    return '\n'.join(lines)
