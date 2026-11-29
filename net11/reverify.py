"""Refute -> re-verify -> roll back (config 'reverify'; the task interface's --reverify hook). `net post finding "<what is wrong and how
it was checked>" --refutes <sub>[@<n>]` refutes the interface's accepted version <sub>@<n> (a bare sub-goal: its current one); no
--attempt, the post is the evidence (at least 4 words besides the references). The version's author does not count, each agent once per
version, at most rate_n counted per agent per rate_s. When 2 distinct agents (not the author) refuted the same live version, the
interface is asked to RE-VERIFY it (once per version): not ok -> it rolls back to the most recent earlier version (or the reference);
not supported -> the refutes stay information. The author, the refuters and the agents who read the version are told."""
import re, threading
from . import core, gateway as gwy
from .core import LOCK, log, short, hhmm

N, MIN_WORDS, RETRY_N, RECENT_S = 2, 4, 3, 3600
REF = re.compile(r'^([A-Za-z0-9_.\-]+)@(\d+|current)$')
RUN = set()   # re-verifications being asked now (not persisted)


def init():
    from . import info
    core.S.setdefault('o9r', {'acc': {}, 'rate': {}, 'users': {}})
    if not core.on('reverify'): return
    info.REFUTERS.append(classify); info.TARGETS['acc'] = Refute
    core.every(lambda: min(15.0, max(1.0, core.C['reverify_retry_s'] / 2)), loop, 'reverify_loop')


def R(): return core.S['o9r']
def classify(t, sg):
    m = REF.match(t)
    if m: return ('acc', (m.group(1), None if m.group(2) == 'current' else int(m.group(2))))
    return ('acc', (t, None)) if not t.isdigit() and gwy.sub_get(t, sg) else None
def versions(k):
    d = gwy.admin('GET', '/versions?' + gwy.query('item', k), timeout=20)
    if d.get('infra') or d.get('supported') is True: return d
    if 'http' in d: return {'supported': False, 'why': f"the task interface has no re-verify hook (HTTP {d['http']})" if d['http'] else 'this run has no task interface'}
    return {'supported': False, 'why': d.get('why') or 'the task interface cannot re-check its accepted results'}
def ago(t, now): return f"{max(0, int((now - t) / 60))}m ago" if t else '?'
def counted(r): return [x['agent'] for x in r['refs'] if x['counted']]
def rate(aid, now): L = [t for t in R()['rate'].get(aid, []) if now - t < core.C['reverify_rate_s']]; R()['rate'][aid] = L; return L
def words(text, refs):
    drop = {x.lower() for k, v in refs for x in (k, f'{k}@{v}')}
    return len([w for w in re.findall(r"[A-Za-z0-9][\w.'%-]*", text) if w.lower() not in drop and not REF.match(w)])
def met(x): return f"{x:.3f}{gwy.unit()}" if isinstance(x, (int, float)) else '?'   # a metric as the interface displays it (its unit; '' = none)
def entry(k, v, e):   # (LOCK) the network's record of version k@v (created at its first refute); 'metric' kept under the interface's name
    key = f'{k}@{v}'; r = R()['acc'].get(key)
    if r is None: r = R()['acc'][key] = {'k': k, 'v': v, 'author': e['agent'], **gwy.wire(metric=e.get('metric')), 't_acc': e.get('t'), 'refs': [], 'state': 'open',
                                         'result': None, 'tries': 0, 'last_try': 0.0}
    rv = e.get('reverify')
    if rv and r['state'] in ('open', 'checking') and key not in RUN: r['state'] = 'passed' if rv.get('ok') else 'rolled back'; r['result'] = rv
    return r


class Refute:
    @staticmethod
    def sub(p): return p[0]
    @staticmethod
    def check(aid, acc):   # (outside LOCK) the interface's versions -> ([(k, v, entry or None, V)], None) or (None, error)
        targets = []; sg = gwy.subgoals()
        for k, v in dict.fromkeys(acc):
            if not gwy.sub_get(k, sg): return None, gwy.unknown_sub(k, sg) + '; nothing was posted'
            V = versions(k)
            if V.get('infra'): return None, f"error: {V.get('error')}; nothing was posted, try again in a minute"
            if v == 0: return None, f"error: {k}@0 is the reference, not an accepted result; nothing was posted"
            if V.get('supported') is not True: targets.append((k, v, None, V)); continue
            if V.get('error'): return None, f"error: {V['error']}; nothing was posted"
            vv = V.get('current') if v is None else v
            if not vv: return None, f"error: {k} has no accepted result to refute ({k}@0 is the reference); nothing was posted"
            e = next((x for x in V.get('versions') or [] if x.get('v') == vv), None)
            if e is None:
                return None, (f"error: {k}@{vv} is not an accepted version of {k} (accepted: {', '.join(x['ref'] for x in V.get('versions') or []) or 'none'}; "
                              f"the current one is {V.get('current_ref')}); nothing was posted")
            if any((k, vv) == (t[0], t[1]) for t in targets): continue
            targets.append((k, vv, e, V))
        return targets, None
    @staticmethod
    def apply(aid, m, targets, ctx):
        now = core.now(); trig = []
        with LOCK:
            w = words(ctx['text'] + ' ' + ctx['detail'], [(t[0], t[1]) for t in targets])
            lines = [record(aid, m, k, v, e, V, w, ctx['text'], now, trig) for k, v, e, V in targets]
        for key in trig: start(key)
        return 'Refutes of accepted results: ' + ('\n  '.join([''] + lines) if len(lines) > 1 else lines[0])
def record(aid, m, k, v, e, V, nw, text, now, trig):   # (LOCK) one reference of a refute post -> one reply line
    key = f'{k}@{v}' if v is not None else k
    if e is None:
        log('acc_refute', agent=aid, ref=key, sub=k, post=m['id'], counted=False, why='not supported', words=nw)
        return f"{key}: recorded as information on {k} ({V.get('why')})."
    r = entry(k, v, e); n0 = len(counted(r)); ok, why = False, ''
    sp = met(r[gwy.wk('metric')]); desc = f"{key} ({sp} by {r['author']}, accepted {ago(r['t_acc'], now)})"
    res = r.get('result') or {}
    if r['state'] == 'rolled back' or str(e.get('state', '')).startswith('rolled back'):
        why = 'rolled back'; txt = f"{key} was already rolled back ({res.get('reason') or str(e.get('state'))[13:]}); your refute is recorded on it."
    elif r['state'] == 'passed':
        why = 'passed'; txt = f"{key} passed the task interface's re-check at {hhmm(res.get('t') or now)} ({res.get('reason')}): your refute is recorded on it and triggers nothing."
    elif r['state'] == 'not supported': why = 'not supported'; txt = f"{key}: recorded as information ({res.get('why')})."
    elif aid == r['author']:
        why = 'author'; txt = (f"you authored {key}: your refute is recorded on it but does not count (the author's does not). If it is wrong, deliver a "
                               "correct version, or say what is wrong in the sub-goal's file.")
    elif aid in counted(r): why = 'again'; txt = f"you already refuted {key}: each agent counts once per version ({n0} of {N} so far)."
    elif r['state'] == 'checking':
        why = 'checking'; txt = (f"{desc} is being re-checked by the task interface now (after refutes by {', '.join(counted(r))}): your refute is "
                                 "recorded; the result reaches you at your next `net` command.")
    elif nw < MIN_WORDS: why = 'no evidence'; txt = f"{key}: not counted: say in the post what is wrong and how you checked it; the refute is recorded on {key}."
    elif len(rate(aid, now)) >= core.C['reverify_rate_n']:
        why = 'rate'; nxt = min(R()['rate'][aid]) + core.C['reverify_rate_s']
        txt = (f"{key}: not counted: you have refuted {len(R()['rate'][aid])} accepted results in the last {int(core.C['reverify_rate_s'] / 60)} min; your next one "
               f"counts from {hhmm(nxt)}. The refute is recorded on {key}.")
    else:
        ok, why = True, 'counted'; R()['rate'].setdefault(aid, []).append(now); by = counted(r) + [aid]
        if len(by) >= N:
            r['state'] = 'checking'; r['trigger_t'] = now; trig.append(f'{k}@{v}')
            txt = (f"{desc} is refuted by {', '.join(by)}: the network has the task interface re-check it now; the result reaches you, its author and "
                   "the agents who read it at your next `net` command.")
        else: txt = f"{desc}: your refute is recorded ({len(by)} of the {N} refutes by different agents, not its author, that have the task interface re-check it); its author is told."
        if r['author'] in core.S['agents'] and r['author'] != aid:
            core.news(r['author'], f"REFUTED: your accepted {key} ({sp}) was refuted by {aid} (#{m['id']}): '{short(text, 140)}' · {len(by)} of {N} "
                                   "refutes by different agents have the task interface re-check it.")
    r['refs'].append({'agent': aid, 't': now, 'post': m['id'], 'counted': ok, 'why': why, 'words': nw})
    m.setdefault('refutes_acc', []).append(f'{k}@{v}')
    log('acc_refute', agent=aid, ref=f'{k}@{v}', sub=k, v=v, author=r['author'], post=m['id'], counted=ok, why=why, words=nw, n=len(counted(r)), state=r['state'], **gwy.wire(metric=r[gwy.wk('metric')]))
    return txt
def start(key):
    with LOCK:
        if key in RUN: return
        RUN.add(key); r = R()['acc'][key]; r['tries'] += 1; r['last_try'] = core.now()
        log('acc_trigger', ref=key, by=counted(r), author=r['author'], tries=r['tries'])
    threading.Thread(target=check, args=(key,), daemon=True).start()
def check(key):   # (thread) the answer may take as long as a timing queue
    try:
        with LOCK: r = R()['acc'][key]; k, v, by = r['k'], r['v'], counted(r)
        res = gwy.admin('POST', '/reverify', {'item': k, 'version': v, 'by': by}, timeout=6 * 3600)
        if 'http' in res: res = {'supported': False, 'why': f"the task interface has no re-verify hook (HTTP {res['http']})" if res['http'] else 'this run has no task interface'}
        with LOCK: done(key, res)
    except Exception as e:
        with LOCK: log('error', where='reverify_check', ref=key, err=f'{type(e).__name__}: {e}'[:300])
    finally:
        with LOCK: RUN.discard(key)
def done(key, res):   # (LOCK) passed / rolled back / not supported / not judged
    r = R()['acc'][key]; now = core.now(); k = r['k']; by = counted(r); told = []
    sp = met(r[gwy.wk('metric')])
    def tell(ags, text):
        for x in ags:
            if x in core.S['agents'] and x not in told: core.news(x, text); told.append(x)
    if res.get('supported') is False:
        r['state'] = 'not supported'; r['result'] = {'why': res.get('why'), 't': now}; out = 'not supported'
        tell(by, f"NOT RE-CHECKED: {key}, which you refuted: {res.get('why')}. Your refute stays information on {k}.")
    elif res.get('infra') or res.get('error') or res.get('busy') or 'ok' not in res:
        r['state'] = 'open' if r['tries'] < RETRY_N else 'failed'; r['result'] = {'why': res.get('why') or res.get('error') or 'busy', 't': now}; out = 'not judged'
        if r['state'] == 'failed': tell(by, f"NOT RE-CHECKED: the task interface could not re-check {key} ({r['result']['why']}); your refute stays recorded.")
    elif res.get('ok'):
        r['state'] = 'passed'; r['result'] = res; out = 'passed'
        tell([r['author']] + by, f"RE-CHECKED: {key} ({sp} by {r['author']}) passed the task interface's re-check after refutes by {', '.join(by)} ({res.get('reason')}); it stays. Later refutes of it are recorded and trigger nothing.")
    else:
        r['state'] = 'rolled back'; r['result'] = res; out = 'rolled back'
        cur = res.get('current_ref') or '?'; best = res.get('best'); bs = met(best) if isinstance(best, (int, float)) else f'1{gwy.unit()}, the reference'
        nc = f"the current version of {k} is {cur} ({bs}) again" if res.get('was_current', True) else f"it was no longer the current version; the current one stays {cur} ({bs})"
        tell([r['author']], f"ROLLED BACK: your accepted {key} ({sp}) did not pass the task interface's re-check after refutes by {', '.join(by)}: "
                            f"{res.get('reason')}. {nc[0].upper() + nc[1:]}; a correct version is accepted as usual.")
        tell(by, f"ROLLED BACK: {key} ({sp} by {r['author']}), which you refuted, did not pass the re-check: {res.get('reason')}; {nc}.")
        tell(sorted(x for x in (R()['users'].get(key) or {}) if x not in (r['author'], *by)),
             f"ROLLED BACK: {key} ({sp} by {r['author']}), which you read through the task's tooling, did not pass a re-check after refutes: {res.get('reason')}; {nc}. Do not build on {key}.")
        r['rolled_t'] = now
    log('acc_reverify', ref=key, sub=k, outcome=out, ok=res.get('ok'), reason=str(res.get('reason') or res.get('why') or res.get('error') or '')[:300],
        **gwy.wire(metric=res.get('metric')), accepted=res.get('accepted'), restored=res.get('restored'), current=res.get('current_ref'), already=res.get('already'),
        tries=r['tries'], told=told, by=by, author=r['author'])
    gwy.refresh()
def loop():   # a re-verification the interface could not judge is asked again; a 'checking' one restarts after a restore
    with LOCK:
        now = core.now(); go = []
        for key, r in R()['acc'].items():
            if key in RUN: continue
            if (r['state'] == 'checking' or (r['state'] == 'open' and len(counted(r)) >= N and r['tries'] < RETRY_N)) and now - r['last_try'] >= core.C['reverify_retry_s']:
                r['state'] = 'checking'; go.append(key)
    for key in go: start(key)


class Hook:   # who read a version: the task's tooling's view / claim of a sub-goal, through the pass-through
    @staticmethod
    def post(rq, code, data):
        import json
        if not rq.agent or rq.cmd not in ('view', 'claim') or not rq.item or code != 200: return data
        try: rep = json.loads(data)
        except Exception: return data
        ref = rep.get('version') if isinstance(rep, dict) else None
        if isinstance(ref, str) and '@' in ref and not ref.endswith('@0'):
            with LOCK:
                U = R()['users'].setdefault(ref, {})
                if rq.agent not in U: log('acc_seen', agent=rq.agent, ref=ref)
                U[rq.agent] = core.now()
        return data


def item(k): return sorted((r for r in R()['acc'].values() if r['k'] == k), key=lambda r: -r['v'])
def mark(k, now):   # a refuted current version / a recent rollback, for the item's row and block
    for r in item(k):
        if r['state'] == 'rolled back' and now - (r.get('rolled_t') or 0) < RECENT_S: return f"{k}@{r['v']} rolled back {ago(r['rolled_t'], now)}"
        if r['state'] in ('open', 'checking') and counted(r): return f"{k}@{r['v']} " + ('being re-checked' if r['state'] == 'checking' else f"refuted {len(counted(r))}/{N}")
    return ''
def block_mark(aid, g, now):
    t = mark(g['item'], now)
    return [f"  accepted result: {t} · `net file {g['item']}` lists the versions"] if t else []
def file_lines(aid, k, now):   # `net file <sub>`: the accepted versions with their refutes and re-checks
    V = versions(k)
    if V.get('supported') is not True or V.get('error'):
        with LOCK: Rs = item(k)
        return ([f"refutes of accepted results on {k} (recorded as information; {V.get('why') or V.get('error')}):"]
                + [f"  {r['k']}@{r['v']}: refuted by {', '.join(x['agent'] for x in r['refs'])}" for r in Rs]) if Rs else []
    L = [f"accepted versions of {k} (refer to one as {k}@<n>; `net post finding \"<what is wrong and how you checked>\" --refutes {k}@<n>` refutes one):"]
    with LOCK: Rs = {r['v']: r for r in item(k)}
    for x in list(reversed(V.get('versions') or []))[:8]:
        r = Rs.get(x['v']); st = x.get('state') or ''
        s = f"  {x['ref']} {x['metric']:.3f}{gwy.unit()} by {x['agent']}, {ago(x['t'], now)}" + (' (current)' if x['v'] == V.get('current') else '')
        if st.startswith('rolled back'): s += f" · ROLLED BACK: {st[13:]}"
        elif (x.get('reverify') or {}).get('ok'): s += f" · passed a re-check ({x['reverify'].get('reason')})"
        if r and r['refs']:
            s += f" · refuted by {', '.join(dict.fromkeys(y['agent'] for y in r['refs']))}" + (f" ({len(counted(r))} of {N} counted)" if r['state'] == 'open' else ' (being re-checked)' if r['state'] == 'checking' else '')
        L.append(s)
    if V.get('current') == 0: L.append(f"  the current version is the reference ({k}@0)")
    return L
