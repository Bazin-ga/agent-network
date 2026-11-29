"""Reading is open and readers have real work (config 'readers'), on an item somebody writes: each role claimable by one reader at a
time (a 20-min claim, renewed by claiming again; one claim per agent; a writer holds none), at most reader_cap readers per item, a role
closed once delivered until the item progresses. VERIFY (`net verify <sub>`: validation cases in the reader's verify/<sub>/ folder;
`--done` has the task interface check them against its reference; live cases are checked on every delivery (by an interface that takes
readers' cases); the writer cannot read its verifiers' files (masks); a case set can be refuted and is removed if it fails the re-check), PROBE (`--done`
posts a finding on the item), PROPOSE (a version in the public area; the writer decides; a proposer comes first in the queue)."""
import os, re, shutil, threading
from . import core, gateway as gwy
from .core import LOCK, log, short, one_line, hhmm

ROLES = ('verify', 'probe', 'propose')
ROLE_CMD = {'verify': 'net verify {k}', 'probe': 'net probe {k}', 'propose': 'net propose {k}'}
ROLE_WHAT = {'verify': 'validation cases its writer cannot see', 'probe': 'study or measure it, post what you find',
             'propose': 'an alternative version or plan in the public area'}
CASE_N, CASE_MAX, CASE_TOTAL = 8, 4 << 20, 16 << 20
CREF = re.compile(r'^([A-Za-z0-9_.\-]+):c(\d+|ases)$')
RUN = set()   # case checks running now (not persisted)


def init():
    from . import info
    for k, v in (('roles', []), ('cases', {}), ('props', []), ('rechk', set())): core.S['w'].setdefault(k, v)
    if not core.on('readers'): return
    core.command('verify')(cmd_verify); core.command('probe')(cmd_probe); core.command('propose')(cmd_propose)
    info.REFUTERS.insert(0, lambda t, sg: ('case', (CREF.match(t).group(1), CREF.match(t).group(2))) if CREF.match(t) else None)
    info.TARGETS['case'] = Refute


def W(): return core.S['w']
def lease_s(): return core.C['role_lease_s']
def live(k=None, agent=None, now=None):   # (LOCK) live reader claims, optionally of one item / agent
    if not core.on('readers'): return []
    now = now or core.now()
    return [r for r in W()['roles'] if r['state'] == 'live' and now - r['lease_t'] < lease_s() and (k is None or r['item'] == k) and (agent is None or r['agent'] == agent)]
def last_prog(k):   # the item's last progress: a rise of its progress count in the summaries (staffing's stint record) or an accepted delivery
    from . import staffing
    return max(staffing.track_of(k).get('last_progress') or 0.0, W().get('prog', {}).get(k, 0.0))
def cases_ok(g): return isinstance(g, dict) and 'cases' in g   # the task interface checks deliveries against readers' cases (its summaries count them)
def role_open(k, role, g, now):   # (LOCK) offered, nobody holds it, not done since the item's last progress
    if role == 'verify' and (not cases_ok(g) or case_room(k) <= 0): return False
    if any(r['role'] == role for r in live(k, now=now)): return False
    lp = last_prog(k)
    return not any(r['item'] == k and r['role'] == role and r['state'] == 'done' and r.get('end_t', 0) >= lp for r in W()['roles'])
def open_roles(k, g, now): return [r for r in ROLES if role_open(k, r, g, now)] if core.on('readers') else []
def slots(k, g, now): return min(core.C['reader_cap'], len(live(k, now=now)) + len(open_roles(k, g, now)))
def roles_text(k, g, aid, now):   # the open roles aid may claim
    if g is None or len(live(k, now=now)) >= core.C['reader_cap']: return ''
    return ', '.join(f"{r} (`{ROLE_CMD[r].format(k=k)}`: {ROLE_WHAT[r]})" for r in open_roles(k, g, now))
def end_all(aid, now, why):   # (LOCK) aid's live reader claims end (it writes now / sleeps / takes an ask)
    for r in live(agent=aid, now=now): r['state'], r['end_t'] = 'ended', now; log('role', agent=aid, item=r['item'], role=r['role'], op='end', why=why)
def obj(k, sg, now):   # (LOCK) an item for reader work -> (summary-like dict or None, its writer): a sub-goal, or a live ask as '#N'
    from . import asks, leases
    if str(k).startswith('#') and str(k)[1:].isdigit():
        m = asks.mem(int(str(k)[1:]))
        if not asks.live(m): return None, None
        return {'item': f"#{m['id']}", 'ask': True, 'state': 'OPEN', 'sub': m['sub'], 'value': asks.value(m, sg)}, (m.get('taker') if m['status'] == 'taken' else None)
    g = gwy.sub_get(k, sg); return g, leases.writer(g, now) if g else None
def cur(aid, role, k, now): return next((r for r in live(k, agent=aid, now=now) if r['role'] == role), None)
def claim(aid, k, role, now):   # (LOCK) -> (claim, None) or (None, refusal)
    from . import leases, staffing
    sg = gwy.subgoals(); g, wr = obj(k, sg, now)
    if g is None: return None, (f'error: {k} is not a live ask (`net asks` lists them)' if str(k).startswith('#') else gwy.unknown_sub(k, sg))
    if g.get('state') in gwy.DONE or (not g.get('ask') and gwy.sub_value(g) <= 0): return None, f'error: {k} is done'
    if g.get('ask') and not wr: return None, f"error: ask {k} is open: take it (`net take {k[1:]}`) as your write lease"
    if role == 'verify' and not cases_ok(g):
        return None, f"error: this task interface cannot check deliveries against readers' cases; on {k} probe it (`net probe {k}`) or propose a version (`net propose {k}`)"
    if wr == aid: return None, f"error: you write {k}: reader work on it is for others (ask for help with `net ask`, or split it: `net split`)"
    mine = leases.lease_of(aid, sg, now)
    if mine: return None, f"error: you write {leases.lease_text(*mine)}: one thing at a time (finish or give it back first)"
    c = next(iter(live(agent=aid, now=now)), None)
    if c and (c['item'], c['role']) == (k, role): c['lease_t'] = now; log('role', agent=aid, item=k, role=role, op='renew'); return c, None
    other = next((r for r in live(k, now=now) if r['role'] == role), None)
    if other: return None, f"not claimed: {other['agent']} {role}s {k} now (until {hhmm(other['lease_t'] + lease_s())})" + alt(k, g, aid, now)
    if not role_open(k, role, g, now): return None, f"not claimed: {k}'s {role} work was done since its last progress" + alt(k, g, aid, now)
    if len(live(k, now=now)) >= core.C['reader_cap']:
        return None, f"not claimed: {k} has as many readers as it takes ({', '.join(r['agent'] for r in live(k, now=now))})" + alt(k, g, aid, now)
    if c: c['state'], c['end_t'] = 'ended', now; log('role', agent=aid, item=c['item'], role=c['role'], op='end', why='next role')
    r = {'id': len(W()['roles']) + 1, 'agent': aid, 'item': k, 'role': role, 't': now, 'lease_t': now, 'state': 'live', 'writer': wr}
    W()['roles'].append(r); staffing.deal_done(aid, now, 'role'); core.S['rdeal'].pop(aid, None)
    a = core.agent(aid)
    if a.get('sleeping'): a['sleeping'] = a['asleep_t'] = None; log('sleep_cancelled', agent=aid, cmd=role)
    log('role', agent=aid, item=k, role=role, op='claim', writer=wr, readers=len(live(k, now=now)), prev=(c or {}).get('item'))
    return r, None
def alt(k, g, aid, now):   # ' Open on X: ...', or another offer
    from . import staffing
    t = roles_text(k, g, aid, now)
    if t: return f'. Open on {k}: {t}.'
    d = staffing.offer_text(aid, now); return ('.' + d) if d else '.'
def done(aid, k, role, now, **kw):   # (LOCK) the role on k is delivered (claimed or not: work is never refused)
    r = cur(aid, role, k, now)
    if r is None:
        r = {'id': len(W()['roles']) + 1, 'agent': aid, 'item': k, 'role': role, 't': now, 'lease_t': now, 'state': 'live', 'writer': None, 'unclaimed': True}
        W()['roles'].append(r)
    r['state'], r['end_t'] = 'done', now; r.update(kw); core.agent(aid)['last_contrib'] = now
    log('role', agent=aid, item=k, role=role, op='done', unclaimed=bool(r.get('unclaimed')), **{x: v for x, v in kw.items() if x in ('post', 'proposal', 'set')})
    return r
def proposers(key): return {p['agent'] for p in W().get('props', []) if p['item'] == key}
def undecided(k): return [p for p in W().get('props', []) if p['item'] == k and not p.get('decision')]
def used_proposal_t(key):   # when the writer of key last used a proposal on it (0.0: never); a decision is (verb, why, t)
    t = 0.0
    for p in W().get('props', []):
        if p['item'] != key or not p.get('decision'): continue
        verb, _why, at = p['decision']
        if verb == 'use': t = max(t, at)
    return t
def tick(now):   # (LOCK) reader claims whose lease ran out; case checks due again -> case sets to start outside LOCK
    for r in W()['roles']:
        if r['state'] == 'live' and now - r['lease_t'] >= lease_s(): r['state'], r['end_t'] = 'expired', now; log('role', agent=r['agent'], item=r['item'], role=r['role'], op='expired')
    todo = [c for v in W()['cases'].values() for c in v if c.get('retry_t') and now >= c['retry_t'] and c['id'] not in RUN]
    for c in todo: c.pop('retry_t', None)
    return todo


# ------------------------------------------------------------- verify: validation cases
def worktree(aid):
    from . import files
    rd = files.run_dir(); return os.path.join(rd, 'agents', aid) if rd else os.path.join(core.A.home, 'agents', aid)
def case_folder(aid, k): return os.path.join(worktree(aid), 'verify', k)
def cases(k): return W()['cases'].setdefault(k, [])
def case_room(k): return CASE_N - sum(len(c['files']) for c in W().get('cases', {}).get(k, []) if c['state'] in ('live', 'checking'))
def cases_live(k): return [c for c in W().get('cases', {}).get(k, []) if c['state'] == 'live']
def cases_root(): return os.path.join(core.NETDIR, 'cases')   # = the interface's cases directory (svc.sh: RUN_ROOT/kb/net/cases), never visible to agents
def verifiers(k, now):   # (LOCK) whose material the writer of k must not see: live verify claims, authors of live case sets
    if not core.on('readers'): return set()
    return {r['agent'] for r in live(k, now=now) if r['role'] == 'verify'} | {c['agent'] for c in cases_live(k)}
def masks_wanted(now, sg):   # writer (or an agent about to take the item) -> the item's verifiers
    from . import leases
    w = {}
    for g in sg:
        vs = verifiers(g['item'], now)
        if not vs: continue
        for x in {leases.writer(g, now)} | {a for a, kk in W()['pending'].items() if kk == g['item']}:
            if x: w.setdefault(x, set()).update(vs - {x})
    return w
def cmd_verify(aid, args):   # `net verify <sub>` (reader cases); `net verify <number>` is the blind-check slot
    from . import checks
    if not args.get('sub'): return checks.cmd_check(aid, 'verify', args)
    k = str(args.get('sub') or '').strip(); now = core.now()
    if args.get('drop'):
        with LOCK:
            r = cur(aid, 'verify', k, now)
            if not r: return f'error: you do not verify {k}'
            r['state'], r['end_t'] = 'dropped', now; log('role', agent=aid, item=k, role='verify', op='drop')
        checks.blind_sync(); return f'ok: you no longer verify {k}.'
    if args.get('done') is not None: return cases_deliver(aid, k, one_line(args.get('done')), now)
    with LOCK:
        r, err = claim(aid, k, 'verify', now)
        if err: return err
        renew = r['t'] != now; wr = r.get('writer')
    if not renew and wr and not checks.blind_sync(wr):   # fail closed: the writer must not see the reader's files
        with LOCK: r['state'], r['end_t'] = 'refused', now; log('role', agent=aid, item=k, role='verify', op='refused', why='mask')
        checks.blind_sync(wr)
        return f"error: verifying {k} could not be started (your files could not be hidden from its writer); retry in a minute or pick other work"
    with LOCK:
        g = gwy.sub_get(k, gwy.subgoals()) or {}; fold = case_folder(aid, k)
        try: os.makedirs(fold, exist_ok=True)
        except OSError: pass
        if renew: return f"ok: your claim to verify {k} is renewed ({int(lease_s() / 60)} min). Deliver: `net verify {k} --done \"<what the cases check>\"`."
        lv = cases_live(k)
        return (f"ok: you verify {k} for {int(lease_s() / 60)} min (`net verify {k}` renews): build validation cases its writer" + (f" {wr}" if wr else '')
                + f" cannot see, tests that a wrong or lazy version fails (edge cases, sizes, structures the hidden problems may not cover). Write them into "
                f"{fold}/ (at most {CASE_N} files; nowhere else: the public area is read by everyone). {g.get('cases_help') or ''} Then `net verify {k} --done "
                f"\"<what the cases check>\"`: the task interface checks them against its reference, and from then on every delivery to {k} is checked against "
                f"them. While you verify {k} and while your cases are live, its writer cannot read your files."
                + (f" {sum(len(c['files']) for c in lv)} case(s) by readers are live on {k} already." if lv else ''))
def cases_deliver(aid, k, what, now):
    from . import leases
    fold = case_folder(aid, k)
    with LOCK:
        sg = gwy.subgoals(); g = gwy.sub_get(k, sg)
        if g is None: return gwy.unknown_sub(k, sg)
        if not cases_ok(g): return "error: this task interface cannot check deliveries against readers' cases"
        if leases.writer(g, now) == aid: return f'error: you write {k}: validation cases come from its readers'
        busy = [c for c in cases(k) if c['agent'] == aid and c['state'] == 'checking']
        if busy: return f"error: your case set c{busy[0]['id']} on {k} is being checked now; its result reaches you at your next `net` command"
    if not what: return f'error: say what the cases check: net verify {k} --done "<what the cases check>"'
    with LOCK:
        if not cur(aid, 'verify', k, now): return f'error: claim it first (`net verify {k}`), so that its writer cannot see your files while you deliver'
        room = case_room(k)
    try: names = sorted(f for f in os.listdir(fold) if f.endswith('.json') and not f.startswith('.') and os.path.isfile(os.path.join(fold, f)))
    except OSError: names = []
    if not names: return f"error: no case files in {fold}/ (one problem per .json file there, then `net verify {k} --done \"<what they check>\"`)"
    if len(names) > room: return f'error: {len(names)} case files in {fold}/, but {k} has room for {max(0, room)} more (at most {CASE_N} live cases per item): keep the strongest'
    sizes = {n: os.path.getsize(os.path.join(fold, n)) for n in names}
    big = [n for n, s in sizes.items() if s > CASE_MAX]
    if big or sum(sizes.values()) > CASE_TOTAL: return f"error: case files too large ({', '.join(big) or 'in total'}): at most {CASE_MAX >> 20} MB per file, {CASE_TOTAL >> 20} MB per item"
    with LOCK:
        cid = sum(len(v) for v in W()['cases'].values()) + 1; pend = os.path.join(cases_root(), '.pending', k, f'c{cid}')
        try:
            os.makedirs(pend, exist_ok=True)
            for n in names: shutil.copyfile(os.path.join(fold, n), os.path.join(pend, n))
        except OSError as e: return f'error: the case files could not be collected ({type(e).__name__}); retry'
        c = {'id': cid, 'agent': aid, 'item': k, 't': now, 'files': names, 'what': what, 'state': 'checking', 'tries': 0, 'pend': pend}
        cases(k).append(c); log('cases', item=k, set=cid, agent=aid, op='deliver', n=len(names), bytes=sum(sizes.values()), what=what[:300])
    cases_start(c)
    return (f"ok: case set c{cid} ({len(names)} file(s)) goes to the task interface's check against its reference; the result reaches you at your "
            f"next `net` command. When it passes, every delivery to {k} is checked against it.")
def cases_start(c):
    with LOCK:
        if c['id'] in RUN: return
        RUN.add(c['id']); c['tries'] += 1
    threading.Thread(target=cases_check, args=(c,), daemon=True).start()
def cases_check(c):   # (thread) the reference must solve every case (the task interface's check)
    try:
        res = gwy.admin('POST', '/checkcases', {'item': c['item'], 'dir': c['pend']}, timeout=3 * 3600)
        if 'http' in res: res = dict(res, unsupported=True)
        with LOCK: cases_done(c, res)
    except Exception as e:
        with LOCK: log('error', where='cases_check', set=c['id'], err=f'{type(e).__name__}: {e}'[:300])
    finally:
        with LOCK: RUN.discard(c['id'])
def cases_done(c, res):   # (LOCK)
    from . import leases
    k, now = c['item'], core.now(); recheck = c['state'] == 'live'
    if res.get('busy'):   # the interface rate-limits case checks: wait, without counting a try
        ra = res.get('retry_after'); ra = float(ra) if isinstance(ra, (int, float)) and not isinstance(ra, bool) else 120.0   # 0 means now (netd10w waited 120 s)
        c['tries'] -= 1; c['retry_t'] = now + ra; log('cases', item=k, set=c['id'], op='wait', after_s=res.get('retry_after')); return
    if res.get('infra') or res.get('unsupported') or ('ok' not in res):
        if c['tries'] < 3 and not res.get('unsupported'): c['retry_t'] = now + 120; log('cases', item=k, set=c['id'], op='retry', err=str(res.get('error'))[:200]); return
        if not recheck:
            c['state'] = 'failed'; c['check'] = {'error': str(res.get('error'))[:200], 't': now}
            core.news(c['agent'], f"CASES NOT CHECKED: the task interface could not check your case set c{c['id']} on {k} ({c['check']['error']}); deliver again later.")
        log('cases', item=k, set=c['id'], op='not_checked', err=str(res.get('error'))[:200]); return
    c['check'] = {'ok': res.get('ok'), 'error': res.get('error'), 't': now}
    if recheck:   # a refuted live set
        if res.get('ok'):
            c['rechecked'] = now; log('cases', item=k, set=c['id'], op='recheck_ok')
            for x in {c.get('refuter'), c['agent']} - {None}: core.news(x, f"CASES RE-CHECKED: set c{c['id']} on {k} still passes the reference check; it stays.")
        else: cases_remove(c, now, f"failed the re-check: {res.get('error')}")
        return
    if res.get('ok'):
        dst = os.path.join(cases_root(), k); os.makedirs(dst, exist_ok=True)
        for n in c['files']:
            tmp = os.path.join(dst, f".c{c['id']}-{n}.tmp"); shutil.copyfile(os.path.join(c['pend'], n), tmp); os.replace(tmp, os.path.join(dst, f"c{c['id']}-{n}"))
        c['state'], c['live_t'] = 'live', now; done(c['agent'], k, 'verify', now, set=c['id'])
        log('cases', item=k, set=c['id'], agent=c['agent'], op='live', n=len(c['files']))
        core.news(c['agent'], f"CASES LIVE: your case set c{c['id']} on {k} ({len(c['files'])} file(s)) passed the reference check; every delivery to {k} is checked against it from now on.")
        wr = leases.writer(gwy.sub_get(k, gwy.subgoals()))
        if wr: core.news(wr, f"VALIDATION CASES on {k}: {c['agent']} added {len(c['files'])} case(s) ('{short(c['what'], 90)}'); every delivery of yours is "
                              "checked against them (they are hidden from you; a delivery that fails one is invalid).")
    else:
        c['state'] = 'failed'; log('cases', item=k, set=c['id'], op='failed', err=str(res.get('error'))[:200])
        core.news(c['agent'], f"CASES REJECTED: your case set c{c['id']} on {k} did not pass the task interface's check ({short(res.get('error'), 300)}): a "
                              f"case the task's reference cannot solve validly is not a usable problem. Fix them in {case_folder(c['agent'], k)}/ and "
                              f"`net verify {k} --done \"...\"` again.")
def cases_remove(c, now, why):   # (LOCK) a live set is removed (refuted and failed the re-check)
    from . import leases
    k = c['item']; c['state'], c['removed'] = 'removed', {'t': now, 'why': why}
    for n in c['files']:
        try: os.unlink(os.path.join(cases_root(), k, f"c{c['id']}-{n}"))
        except OSError: pass
    log('cases', item=k, set=c['id'], op='removed', why=why[:200])
    wr = leases.writer(gwy.sub_get(k, gwy.subgoals()))
    for x in {c['agent'], c.get('refuter'), wr} - {None}: core.news(x, f"CASES REMOVED: set c{c['id']} on {k} by {c['agent']} ({why}).")


class Refute:   # `--refutes <sub>:c<n>` / `<sub>:cases`: the set goes back to the reference check once
    @staticmethod
    def sub(p): return p[0]
    @staticmethod
    def apply(aid, m, refs, ctx):
        now = core.now(); extra, go = [], []
        with LOCK:
            for k, n in refs:
                sets = cases_live(k) if n == 'ases' else [c for c in cases_live(k) if str(c['id']) == n]
                if not sets: extra.append(f"{k}:c{n}: no live case set to refute."); continue
                for c in sets:
                    if c['agent'] == aid: extra.append(f"c{c['id']} is yours: deliver a corrected set instead."); continue
                    if c.get('rechecked') or c['id'] in W()['rechk']: extra.append(f"c{c['id']} was re-checked already; your refute is recorded."); continue
                    W()['rechk'].add(c['id']); c['refuter'] = aid; c.setdefault('refutes', []).append({'agent': aid, 'post': m['id'], 't': now}); go.append(c)
                    log('cases', item=k, set=c['id'], op='refuted', agent=aid, post=m['id'])
                    extra.append(f"c{c['id']} on {k} goes back to the task interface's check; a set that fails it is removed (you are told).")
        for c in go:
            pend = os.path.join(cases_root(), '.pending', c['item'], f"c{c['id']}r")
            try:
                os.makedirs(pend, exist_ok=True)
                for n in c['files']: shutil.copyfile(os.path.join(cases_root(), c['item'], f"c{c['id']}-{n}"), os.path.join(pend, n))
                c['pend'] = pend; cases_start(c)
            except OSError as e: log('error', where='cases_recheck', set=c['id'], err=str(e)[:200])
        return ' '.join(extra)


# ------------------------------------------------------------- probe, propose
def cmd_probe(aid, args):
    from . import info
    k = str(args.get('sub') or '').strip(); now = core.now()
    if args.get('drop'):
        with LOCK:
            r = cur(aid, 'probe', k, now)
            if not r: return f'error: you do not probe {k}'
            r['state'], r['end_t'] = 'dropped', now; log('role', agent=aid, item=k, role='probe', op='drop'); return f'ok: you no longer probe {k}.'
    if args.get('done') is not None:
        text = one_line(args.get('done'))
        if not text: return f'error: say what you found: net probe {k} --done "<what you found>"'
        with LOCK:
            sg = gwy.subgoals(); g0, _ = obj(k, sg, now)
            if not g0: return f'error: {k} is not a live ask' if k.startswith('#') else gwy.unknown_sub(k, sg)
            psub = g0['sub'] if g0.get('ask') else k
        out = info.cmd_post(aid, {'type': 'finding', 'text': (f'{k}: ' if g0.get('ask') else '') + text, 'detail': args.get('detail'), 'sub': psub,
                                  'files': args.get('files') or [], 'pub': args.get('pub') or []})
        mm = re.match(r'ok: posted #(\d+)', out or '')
        if not mm: return out
        with LOCK:
            done(aid, k, 'probe', now, post=int(mm.group(1))); wr = obj(k, gwy.subgoals(), now)[1]
            if wr and wr != aid: core.news(wr, f"PROBE on {k} by {aid} (#{mm.group(1)}): {short(text, 160)}")
        from .leases import name
        return out + f"\nProbe of {name(k)} delivered" + (f": its writer {wr} is told." if wr and wr != aid else '.')
    with LOCK:
        r, err = claim(aid, k, 'probe', now)
        if err: return err
        if r['t'] != now: return f"ok: your claim to probe {k} is renewed ({int(lease_s() / 60)} min)."
        wr = r.get('writer'); from .leases import name
        what = ("check its writer's work in progress (its worktree is open to you): test it, measure it, find what is missing" if k.startswith('#') else
                "study its current version or state with the task's own tools (measure it where that applies) and find what limits it")
        return (f"ok: you probe {name(k)} for {int(lease_s() / 60)} min (`net probe {k}` renews): {what}; then `net probe {k} --done \"<what you found>\"` "
                f"(--files <public paths> for scripts / profiles): it is posted on {name(k)}" + (f" and its writer {wr} is told." if wr else '.'))
def cmd_propose(aid, args):
    from . import leases, pub
    k = str(args.get('sub') or '').strip(); now = core.now(); use, dec = args.get('use'), args.get('decline')
    if use not in (None, '') or dec not in (None, ''):
        try: i = int(str(use if use not in (None, '') else dec).lstrip('#'))
        except ValueError: return 'error: net propose <sub> --use <id> | --decline <id> "<why>"'
        why = one_line(args.get('text'))
        with LOCK:
            p = next((x for x in W()['props'] if x['id'] == i), None)
            if not p: return f'error: no proposal #{i}'
            if obj(p['item'], gwy.subgoals(), now)[1] != aid: return f"error: only the writer of {leases.name(p['item'])} decides on its proposals"
            if p.get('decision'): return f"error: proposal #{i} was already decided ({p['decision'][0]})"
            if dec not in (None, '') and not why: return f'error: say why: net propose {p["item"]} --decline {i} "<why>"'
            p['decision'] = ('use' if use not in (None, '') else 'decline', why, now)
            log('proposal', id=i, agent=p['agent'], item=p['item'], op=p['decision'][0], writer=aid, why=why[:200])
            core.news(p['agent'], f"PROPOSAL #{i} on {p['item']}: its writer {aid} " + ('uses it' if p['decision'][0] == 'use' else 'declines it') + (f": {short(why, 140)}" if why else '') + '.')
            if p['decision'][0] == 'use': core.agent(p['agent'])['last_contrib'] = now
            return f"ok: proposal #{i} by {p['agent']}: {p['decision'][0]}d; {p['agent']} is told."
    files = args.get('pub') or []
    if files:
        text = one_line(args.get('text'))
        if not text: return f'error: say what it changes: net propose {k} --files <public paths> "<what it changes>"'
        ps, err = pub.check(files)
        if err: return err
        miss = [p for p in ps if not os.path.exists(pub.host(p))]
        if miss: return f"error: not found in the public area: {', '.join(miss)} (copy your version there first)"
        with LOCK:
            sg = gwy.subgoals(); g, wr = obj(k, sg, now)
            if g is None: return f'error: {k} is not a live ask' if k.startswith('#') else gwy.unknown_sub(k, sg)
            if wr == aid: return f'error: you write {leases.name(k)}: deliver it yourself'
            p = {'id': len(W()['props']) + 1, 'agent': aid, 'item': k, 'files': ps, 'text': text, 't': now, 'writer': wr, 'decision': None}
            W()['props'].append(p); done(aid, k, 'propose', now, proposal=p['id'])
            log('proposal', id=p['id'], agent=aid, item=k, op='deliver', files=ps, writer=wr, text=text[:300])
            if wr: core.news(wr, f"PROPOSAL #{p['id']} for {k} by {aid}: {short(text, 140)} · files: {', '.join(ps)} — use it (copy it into your worktree and "
                                 f"deliver) and say so (`net propose {k} --use {p['id']}`), or `net propose {k} --decline {p['id']} \"<why>\"`.")
            q = [x['agent'] for x in leases.q_order(k)]
            return (f"ok: proposal #{p['id']} for {k} recorded" + (f"; its writer {wr} sees it at its next decision point and decides" if wr else
                    f"; {k} has no writer now: whoever takes it sees it") + (f"; you are #{q.index(aid) + 1} in its queue (proposers first)" if aid in q else
                    f"; as a proposer you come first in {k}'s queue if you join it (`net queue {k}`)") + '.')
    with LOCK:
        r, err = claim(aid, k, 'propose', now)
        if err: return err
        if r['t'] != now: return f"ok: your claim to propose a version of {k} is renewed ({int(lease_s() / 60)} min)."
        return (f"ok: you propose a version of {k} for {int(lease_s() / 60)} min (`net propose {k}` renews): build an alternative or a patch in "
                f"your worktree, copy it to the public area, then `net propose {k} --files <public paths> \"<what it changes>\"`; its writer"
                + (f" {r['writer']}" if r.get('writer') else '') + " decides, and you come first in its queue.")
