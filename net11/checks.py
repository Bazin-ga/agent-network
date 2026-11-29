"""The blind-check slot (config 'check': auto | on | off) and the masks of the open workspace. A submission on a step whose judge attempts
are limited (the interface's attempts_left is finite) becomes a CANDIDATE in the pass-through; a non-author checks it blind (`net verify
<n>`, `net verdict`); pass -> it goes to the judge under the author's name; fail -> a defect reaches the author (`net appeal` sends it
anyway). Masks: who must not read whose material (a checker: the candidate's author; a writer: its item's verifiers; an island opener:
the other openers) is applied by opensbx.py to the live sandboxes (bin/claude applies it to new ones); fail closed."""
import base64, collections, json, math, os, subprocess, sys, threading
from . import core, gateway as gwy
from .core import LOCK, log, short

LIVE = ('pending', 'to_judge', 'judging')
CODE_MAX = 100_000
OPENSBX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'opensbx.py')
BLIND = {}       # agent -> frozenset of masked authors as last applied
BLK = threading.Lock()
JLK = collections.defaultdict(threading.Lock)


def init():
    core.S.setdefault('items', []); core.S.setdefault('cnotes', []); core.S.setdefault('refresh', {})
    for c in core.S['items']:   # restart: a judging thread died with the old process
        if c.get('kind') == 'candidate' and c['status'] == 'judging': c['status'], c['retry_t'] = 'to_judge', 0
    BLIND.clear()
    for c in ('verdict', 'appeal', 'candidate'): core.command(c)(cmd_check_named(c))
    if not core.on('readers'): core.command('verify')(cmd_check_named('verify'))
    core.every(10, loop, 'check_loop', first=True); core.every(10, blind_sync, 'blind_loop')


def lease_s(): return core.C['check_lease_s']
def finite(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
def scarce(s): return core.C['check'] == 'on' or (core.C['check'] == 'auto' and finite(s.get('attempts_left')))
def item(i): L = core.S['items']; return L[i - 1] if isinstance(i, int) and 0 < i <= len(L) else None
def add_item(**kw): it = {'id': len(core.S['items']) + 1, 't': core.now(), **kw}; core.S['items'].append(it); return it
def cnote(i): L = core.S['cnotes']; return L[i - 1] if isinstance(i, int) and 0 < i <= len(L) else None
def add_note(**kw): it = {'id': len(core.S['cnotes']) + 1, 't': core.now(), **kw}; core.S['cnotes'].append(it); return it
def cands(pid=None, step=None, status=None):
    return [c for c in core.S['items'] if c['kind'] == 'candidate' and (pid is None or c['pid'] == pid) and (step is None or c['step'] == step) and (status is None or c['status'] in status)]
def live_candidates(): return cands(status=LIVE)
def lease_ok(c, now): return bool(c.get('lease')) and now - c['lease'][1] < lease_s()
def watchers(c): return {c['author']} | {ch['agent'] for ch in c['checks']}
def notify(aids, iid):
    for x in set(aids):
        if x and '@' not in x: core.agent(x).setdefault('cnews', []).append(iid)
def att(x): return 'no limit on judge attempts' if not finite(x) else f'{x} judge attempt(s) left'
def where(c): return f"{c['pid']} step index {c['step']}"
def status_text(c, now):
    st = c['status']
    if st == 'pending': return (f"being checked by {c['lease'][0]}" if lease_ok(c, now) else 'waiting for a check') + f" ({int((now - c['t']) / 60)} min since submitted)"
    return {'to_judge': 'passed the check, waiting for the judge', 'judging': 'at the judge', 'adopted': 'judged CORRECT', 'judged_wrong': 'judged WRONG',
            'rejected': 'rejected by a check (not judged)', 'superseded': 'superseded (not judged)', 'closed': 'not judged: no attempts left', 'error': 'could not be judged'}.get(st, st)
def news_line(it):
    c = item(it['cand']); ref = f"candidate #{c['id']} ({where(c)}, by {c['author']})"
    if it['kind'] == 'defect' and it['author'] != 'judge':
        return f"{ref}: check by {it['author']} FAILED: {short(it['text'], 160)} — nothing went to the judge (author: fix and submit again, or `net appeal {c['id']} \"<why>\"`; details: `net candidate {c['id']}`)"
    if it['kind'] == 'defect': return f"{ref}: judge: WRONG ({short(it['text'], 120)}); {att((c.get('judge') or {}).get('attempts_left'))}"
    if it['kind'] == 'judgment': return f"{ref}: judge: CORRECT" + (f" ({short(it['text'], 100)})" if it.get('text') else '')
    return f"{ref}: {short(it['text'], 160)}"
def task_text(p, upto=None):   # the task up to a step (never the handoff note: it may carry the author's reasoning)
    out = [f"SUB-GOAL {p['item']} {p.get('name', '')} [{p.get('state')}]", str(p.get('description') or ''), 'I/O: ' + str(p.get('io') or ''),
           'DEPENDENCIES (prepended to every step):\n' + str(p.get('dependencies') or '')]
    for s in p['steps']:
        if upto is not None and s['index'] > upto: break
        out.append(f"--- step index {s['index']} ({s.get('step')}) " + ('SOLVED' if s['solved'] else f"open, {att(s.get('attempts_left'))}") + (' (given)' if s.get('given') else '')
                   + f"\n{s.get('description', '')}\n{s.get('function_header', '')}\n{s.get('return_line', '')}"
                   + (f"\nACCEPTED CODE:\n{s['accepted_code']}" if s.get('accepted_code') and s['index'] != upto else ''))
    return '\n'.join(out)
def b64(s): return base64.b64encode(s.encode()).decode()


# ------------------------------------------------------------- masks
def checker_want(now):   # checker -> authors of the candidates whose check lease it holds now
    w = collections.defaultdict(set)
    for c in cands(status=('pending',)):
        if lease_ok(c, now): w[c['lease'][0]].add(c['author'])
    return w
def want(now):   # who must not see whose material now: checkers, writers of items with verifiers, openers of an islands run, planners (net12)
    from . import islands, plan, readers
    sg = gwy.cached() or []; out = collections.defaultdict(set)
    for w in (checker_want(now), readers.masks_wanted(now, sg) if core.on('readers') else {}, islands.opener_masks(now, sg) if core.on('islands') else {},
              plan.planner_masks(now, sg) if core.on('plan') else {}):
        for x, vs in w.items(): out[x] |= set(vs) - {x}
    return out
def blind_sync(only=None):   # call OUTSIDE LOCK; False if a mask could not be applied for `only` / any agent
    with BLK:
        with LOCK: w = want(core.now())
        todo = [only] if only else sorted(set(w) | set(BLIND)); ok = True
        for ck in todo:
            new = frozenset(w.get(ck, ()))
            if not only and BLIND.get(ck, frozenset()) == new: continue
            t0 = core.now()
            try:
                r = subprocess.run([sys.executable, '-I', OPENSBX, 'set', core.A.home, ck, ','.join(sorted(new))], capture_output=True, text=True, timeout=90)
                lines = r.stdout.strip().splitlines(); res = json.loads(lines[-1]) if lines else {'ok': False, 'err': [r.stderr.strip()[-300:]]}
            except Exception as e: res = {'ok': False, 'err': [f'{type(e).__name__}: {e}'[:300]]}
            with LOCK: log('blind_mask', checker=ck, authors=sorted(new), ok=bool(res.get('ok')), sandboxes=res.get('sandboxes'), open_files=res.get('open_files'),
                           err=res.get('err'), ms=round(1000 * (core.now() - t0)))
            if res.get('ok'): BLIND[ck] = new
            else: BLIND.pop(ck, None); ok = False
        return ok


# ------------------------------------------------------------- the pass-through: a submit on a scarce step becomes a candidate
def refresh_claim(au, pid, why):   # while a submission of the owner is in flight its claim does not lapse
    with gwy.GLK[pid]:
        try:
            p = gwy.api('netd', {'cmd': 'view', 'item': pid}, timeout=120)
            r = gwy.api(au, {'cmd': 'claim', 'item': pid}, timeout=120) if p.get('owner') == au else None
        except Exception as e: r = {'error': f'{type(e).__name__}: {e}'}
    with LOCK:
        core.S['refresh'][f'{au}/{pid}'] = core.now()
        if r is not None: log('claim_refresh', agent=au, pid=pid, why=why, ok='error' not in r, err=str(r.get('error') or '')[:200] or None)
    return r is not None and 'error' not in r
class Hook:
    @staticmethod
    def pre(rq):   # None = forward unchanged; else the reply instead (anything the gateway would refuse is forwarded)
        if core.C['check'] == 'off' or not gwy.GW or rq.cmd != 'submit' or not rq.agent: return None
        ag, d = rq.agent, rq.d; pid, i, code = rq.item, d.get('step'), d.get('code')
        if not isinstance(i, int) or isinstance(i, bool) or not isinstance(code, str) or not code.strip() or len(code) > CODE_MAX: return None
        p = gwy.api('netd', {'cmd': 'view', 'item': pid}, timeout=120)
        if 'error' in p or p.get('owner') != ag or p.get('state') in gwy.DONE: return None
        st = p.get('steps') or []
        if not 0 <= i < len(st) or st[i].get('solved') or not all(s.get('solved') for s in st[:i]): return None
        s = st[i]; al = s.get('attempts_left')
        if finite(al) and al <= 0: return None
        if not scarce(s):
            with LOCK: log('submit_forwarded', agent=ag, pid=pid, step=i, attempts_left=al)
            return None
        now = core.now(); note = (str(d.get('note') or '').strip().splitlines() or [''])[0][:300]
        with LOCK:
            old = [o for o in cands(pid, i, ('pending',)) if o['author'] == ag]; live = [o for o in cands(pid, i, LIVE) if o not in old]
            if finite(al) and len(live) >= al:
                log('put_refused', agent=ag, pid=pid, step=i, live=[o['id'] for o in live], attempts_left=al)
                return {'error': f"step index {i} of {pid} already has {len(live)} candidate(s) waiting for a blind check or the judge "
                                 f"({', '.join('#%d by %s' % (o['id'], o['author']) for o in live)}), as many as its judge attempts left ({al}); "
                                 "this submission was not queued and used no attempt. Their results appear in `net view` (BLIND CHECKS)."}
            c = add_item(kind='candidate', author=ag, pid=pid, step=i, step_name=str(s.get('step', i)), code=code, note=note, status='pending', checks=[], lease=None,
                         judge=None, defects=[], attempts_left=al)
            for o in old: o['status'], o['superseded_by'], o['lease'] = 'superseded', c['id'], None; log('superseded', id=o['id'], by=c['id'], agent=ag)
            log('put', agent=ag, id=c['id'], pid=pid, step=i, note=note, size=len(code), attempts_left=al, replaces=[o['id'] for o in old])
            others = [o for o in live if o['author'] != ag]
            wait = sorted((o for o in cands(status=('pending',)) if o['author'] != ag and not lease_ok(o, now) and not any(ch['agent'] == ag for ch in o['checks'])), key=lambda o: o['t'])[:2]
        refresh_claim(ag, pid, 'submit')
        why = (f"queued for a blind check by another agent as candidate #{c['id']}: no judge attempt is used until it passes ({att(al)} for this step, "
               "team-wide); the judgment appears in `net view` (BLIND CHECKS / NEWS)" + (f"; it replaces your unchecked candidate {', '.join('#%d' % o['id'] for o in old)}" if old else '')
               + (f"; also waiting on this step: {', '.join('#%d by %s' % (o['id'], o['author']) for o in others)}" if others else '')
               + ". You keep this sub-goal meanwhile. While you wait, prepare the next step" + (f" or check another agent's candidate: {', '.join('`net verify %d`' % o['id'] for o in wait)}" if wait else '') + '.')
        return gwy.outbound({'item': pid, 'step': i, 'correct': None, 'queued': True, 'candidate': c['id'], 'why': why, 'attempts_left': al,
                             'progress': sum(1 for x in st if x.get('solved')), 'state': p.get('state')})   # the reply in the interface's names


# ------------------------------------------------------------- the judge
def judge_async(c, route):
    c['status'] = 'judging'; c.setdefault('route', route); c['judging_t'] = core.now()
    threading.Thread(target=_judge, args=(c,), daemon=True).start()
def _judge(c):
    pid, step, au = c['pid'], c['step'], c['author']; ident = how = None; solved_now = None
    with JLK[pid]:
        try:
            p = gwy.api('netd', {'cmd': 'view', 'item': pid}, timeout=120)
            if 'error' in p: out = {'error': p['error'], 'infra': True}
            else:
                s = p['steps'][step]; al = s.get('attempts_left')
                if s.get('solved'): out = {'moot': 'superseded', 'why': 'the step was solved meanwhile'}
                elif p.get('state') in gwy.DONE or (finite(al) and al <= 0): out = {'moot': 'closed', 'why': 'the step has no judge attempts left'}
                else:
                    owner = p.get('owner'); out = None
                    if owner == au: ident, how = au, 'author'
                    elif owner and '@' not in owner: ident, how = owner, 'owner'
                    else:
                        ident, how = owner or f'{au}@{pid}', 'proxy'
                        if not owner:
                            r = gwy.api(ident, {'cmd': 'claim', 'item': pid}, timeout=120)
                            if 'error' in r: out = {'error': r['error'], 'infra': True}
                    if out is None:
                        out = gwy.api(ident, {'cmd': 'submit', 'item': pid, 'step': step, 'code': c['code']}, timeout=5 * 3600)
                        if how == 'proxy':
                            try: gwy.api(ident, {'cmd': 'release', 'item': pid, 'note': p.get('handoff_note') or ''}, timeout=120)
                            except Exception as e: log('bg_error', err=f'proxy release {pid}: {e}'[:200])
                    if out.get('correct'):
                        try: solved_now = bool(gwy.api('netd', {'cmd': 'view', 'item': pid}, timeout=120)['steps'][step]['solved'])
                        except Exception: solved_now = True
        except Exception as e: out = {'error': f'judge unreachable ({type(e).__name__}: {e})'[:300], 'infra': True}
    finish(c, out, ident, how, solved_now)
def finish(c, out, ident, how, solved_now):
    now = core.now(); err = str(out.get('error') or '')
    with LOCK:
        gwy.refresh()
        moot = out.get('moot') or ('superseded' if 'already solved' in err else 'closed' if 'no attempts left' in err else None)
        if moot:
            c['status'] = moot; n = add_note(kind='notice', author='judge', cand=c['id'], pid=c['pid'], step=c['step'], text=f"not judged: {out.get('why') or err}")
            notify(watchers(c), n['id']); log('judged', cand=c['id'], pid=c['pid'], step=c['step'], author=c['author'], correct=None, why=(out.get('why') or err)[:200], how=how, route=c.get('route'))
            return
        if 'error' in out or out.get('infra'):   # not a verdict on this code: retry
            c['judge_tries'] = c.get('judge_tries', 0) + 1
            if c['judge_tries'] >= 30:
                c['status'] = 'error'; n = add_note(kind='notice', author='judge', cand=c['id'], pid=c['pid'], step=c['step'], text=f"could not be judged ({short(err or out.get('why'), 120)}); submit it again")
                notify({c['author']}, n['id']); log('judge_failed', cand=c['id'], why=(err or str(out.get('why')))[:200]); return
            c['status'], c['retry_t'] = 'to_judge', now + 60; log('judge_retry', cand=c['id'], why=(err or str(out.get('why')))[:200], how=how); return
        ok, why = bool(out.get('correct')), str(out.get('why') or '')
        c['judge'] = {'correct': ok, 'why': why, 't': now, 'identity': ident, 'how': how, 'attempts_left': out.get('attempts_left')}
        if ok:
            c['status'] = 'adopted'; core.agent(c['author'])['last_contrib'] = now
            d = add_note(kind='judgment', author='judge', cand=c['id'], pid=c['pid'], step=c['step'], text=why)
            for o in (cands(c['pid'], c['step'], ('pending',)) if solved_now else []):
                o['status'], o['lease'] = 'superseded', None
                notify(watchers(o), add_note(kind='notice', author='judge', cand=o['id'], pid=o['pid'], step=o['step'], text=f"superseded: candidate #{c['id']} solved the step")['id'])
        else:
            c['status'] = 'judged_wrong'
            d = add_note(kind='defect', author='judge', cand=c['id'], pid=c['pid'], step=c['step'], text=why or 'wrong', check=None); c['defects'].append(d['id'])
            if finite(out.get('attempts_left')) and out['attempts_left'] <= 0:
                for o in cands(c['pid'], c['step'], ('pending',)):
                    o['status'], o['lease'] = 'closed', None
                    notify(watchers(o), add_note(kind='notice', author='judge', cand=o['id'], pid=o['pid'], step=o['step'], text='not judged: the step has no judge attempts left')['id'])
        notify(watchers(c) | ({ident} if how == 'owner' else set()), d['id'])
        log('judged', cand=c['id'], pid=c['pid'], step=c['step'], author=c['author'], correct=ok, why=why[:200], attempts_left=out.get('attempts_left'),
            state=out.get('state'), identity=ident, how=how, route=c.get('route'), waited_s=round(now - c['t']))


# ------------------------------------------------------------- commands and the view
def cmd_check_named(cmd):
    def fn(aid, args): return cmd_check(aid, cmd, args)
    fn.__name__ = f'cmd_{cmd}'
    return fn
def cmd_check(aid, cmd, args):
    from . import islands
    now = core.now()
    if not gwy.GW or (core.C['check'] == 'off' and not core.S['items']): return 'error: there are no blind checks in this run (every submission goes straight to the judge)'
    try: i = int(str(args.get('id') or '0').lstrip('#'))
    except ValueError: return 'error: give a candidate number, e.g. `net verify 12`'
    if cmd == 'verify':
        with LOCK:
            c = item(i)
            if not c or c['kind'] != 'candidate': return f'error: #{i} is not a candidate'
            if c['author'] == aid: return 'error: you cannot check your own candidate'
            if core.on('islands'):
                r = islands.same_island(aid, c['author'])
                if r: log('verify_refused', agent=aid, id=i, why='same island'); return r.format(i=i, author=c['author'])
            if c['status'] != 'pending':
                return f"error: candidate #{i} is {status_text(c, now)}; it needs no check" + (f" (its author replaced it by #{c['superseded_by']})" if c.get('superseded_by') else '')
            if any(ch['agent'] == aid for ch in c['checks']): return f'error: you already checked #{i}'
            if lease_ok(c, now) and c['lease'][0] != aid: return f"error: candidate #{i} is being checked by {c['lease'][0]}; pick another"
            from . import semantic
            c['lease'] = (aid, now); a = core.agent(aid); semantic.add_edge(aid, c['author'], now)
            if a.get('sleeping'): a['sleeping'] = a['asleep_t'] = None; log('sleep_cancelled', agent=aid, cmd=cmd)
            log('verify', agent=aid, id=i, author=c['author'], pid=c['pid'], step=c['step'], waited_s=round(now - c['t']))
        try: p = gwy.api('netd', {'cmd': 'view', 'item': c['pid']}, timeout=120)
        except Exception as e: return f'error: the task gateway is unreachable ({type(e).__name__}); retry in a minute'
        if 'error' in p: return f"error: {p['error']}"
        s = p['steps'][c['step']]
        if s.get('solved') or p.get('state') in gwy.DONE:
            with LOCK:
                if c['status'] == 'pending': c['status'], c['lease'] = ('superseded' if s.get('solved') else 'closed'), None; log('verify_moot', id=i, agent=aid)
            return f"candidate #{i} needs no check any more: its step is {'solved' if s.get('solved') else 'closed'}. Pick other work."
        if not blind_sync(aid):   # the files go out only once the author's material is masked
            with LOCK:
                if c.get('lease') and c['lease'][0] == aid: c['lease'] = None
                log('verify_refused', agent=aid, id=i, why='blind mask failed')
            blind_sync(aid)
            return "error: this blind check could not be started (the author's files could not be hidden from you); retry in a minute or pick other work"
        files = {'TASK.md': b64(task_text(p, upto=c['step']) + f"\n\n=== YOU CHECK the code of step index {c['step']}: candidate.py ==="), 'candidate.py': b64(c['code'])}
        return json.dumps({'dir': f'verify/{i}', 'files': files, 'info': (
            f"blind check of candidate #{i} ({where(c)}, by {c['author']}). You see the task and the code only, never the author's notes. "
            "Write your own checks from the task text (shapes, units, limits, known analytic or special cases, consistency with the earlier steps' "
            f"accepted code) and run them. Then `net verdict {i} pass \"<what you checked>\"` or `net verdict {i} fail \"<the concrete defect>\" "
            f"[--check <file>]`. You have {int(lease_s() / 60)} min; after that the check goes back to the pool.")})
    if cmd == 'verdict':
        v, reason, chk = args.get('verdict'), (args.get('reason') or '').strip(), args.get('check')
        if v not in ('pass', 'fail') or not reason: return 'error: net verdict <id> pass "<what you checked>" | net verdict <id> fail "<the concrete defect>" [--check <file>]'
        try: chk_data = base64.b64decode(chk)[:256 * 1024] if chk else None
        except Exception: return 'error: bad --check file'
        try:
            with LOCK:
                c = item(i)
                if not c or c['kind'] != 'candidate': return f'error: #{i} is not a candidate'
                if c['status'] != 'pending':
                    return f"error: candidate #{i} is {status_text(c, now)}; no verdict needed" + (f" (its author replaced it by #{c['superseded_by']}: `net verify {c['superseded_by']}`)" if c.get('superseded_by') else '')
                if not c.get('lease') or c['lease'][0] != aid: return f'error: run `net verify {i}` first (you do not hold its check)'
                a = core.agent(aid); a['last_contrib'] = now; a['checks'] = a.get('checks', 0) + 1
                c['checks'].append({'agent': aid, 'verdict': v, 'reason': reason[:2000], 't': now}); c['lease'] = None
                if v == 'fail':
                    a['found'] = a.get('found', 0) + 1; cf = None
                    if chk_data: cf = f'check-{i}-{aid}.py'; open(f'{core.TOOLDIR}/{cf}', 'wb').write(chk_data)
                    d = add_note(kind='defect', author=aid, cand=i, pid=c['pid'], step=c['step'], text=reason[:2000], check=cf)
                    c['defects'].append(d['id']); c['status'] = 'rejected'; notify(watchers(c), d['id'])
                    log('verdict', agent=aid, id=i, verdict='fail', defect=d['id'], has_check=bool(cf), reason=reason[:300], author=c['author'], pid=c['pid'], step=c['step'])
                    return f"ok: your defect goes to {c['author']}; candidate #{i} is rejected and nothing goes to the judge (its author may fix it or appeal)."
                log('verdict', agent=aid, id=i, verdict='pass', reason=reason[:300], author=c['author'], pid=c['pid'], step=c['step'])
                judge_async(c, 'check passed')
                return f"ok: candidate #{i} passed your check and goes to the judge under {c['author']}'s name; the judgment appears in your view (NEWS)."
        finally: blind_sync(aid)
    if cmd == 'appeal':
        why = (args.get('why') or '').strip()
        with LOCK:
            c = item(i)
            if not c or c['kind'] != 'candidate' or c['author'] != aid: return 'error: you can only appeal your own candidate'
            if c['status'] != 'rejected': return f"error: candidate #{i} is {status_text(c, now)} (only a candidate rejected by a check can be appealed)"
            if not why: return 'error: say why the defect is wrong: net appeal <id> "<why>"'
            c['appeal'] = {'why': why[:1000], 't': now}; log('appeal', agent=aid, id=i, why=why[:300], pid=c['pid'], step=c['step']); judge_async(c, 'appeal')
            return f"ok: candidate #{i} goes to the judge anyway (it uses one of the step's judge attempts); the judgment appears in your view (NEWS)."
    with LOCK:   # candidate
        c = item(i)
        if not c or c['kind'] != 'candidate': return f'error: #{i} is not a candidate'
        L = [f"candidate #{i} · {where(c)} · by {c['author']} · {status_text(c, now)} · submitted {int((now - c['t']) / 60)} min ago"]
        if c['author'] == aid and c.get('note'): L.append(f"your note: {c['note']}")
        for ch in c['checks']: L.append(f"check by {ch['agent']}: {ch['verdict'].upper()} — {ch['reason']}")
        for di in c['defects']:
            d = cnote(di)
            if d['author'] != 'judge' and d.get('check') and os.path.exists(f"{core.TOOLDIR}/{d['check']}"):
                L.append(f"check script of {d['author']} ({d['check']}):\n" + open(f"{core.TOOLDIR}/{d['check']}", errors='replace').read()[:8000])
        if c.get('appeal'): L.append(f"appeal: {c['appeal']['why']}")
        if c.get('judge'): L.append(f"judge: {'CORRECT' if c['judge']['correct'] else 'WRONG'}" + (f" — {c['judge']['why']}" if c['judge']['why'] else ''))
        if c['author'] == aid or c['status'] not in LIVE: L.append('--- code ---\n' + c['code'])
        log('candidate_show', agent=aid, id=i)
        return '\n'.join(L)
def view_lines(aid, now):   # the BLIND CHECKS section (nothing while the run has no candidate)
    from . import islands
    if not core.S['items']: return []
    me = core.agent(aid); seen = me.setdefault('cseen', set()); C = cands()
    news = [i for i in me.get('cnews', []) if i not in seen]
    waiting = sorted((c for c in C if c['status'] == 'pending' and not lease_ok(c, now)), key=lambda c: c['t'])
    for_me = [c for c in waiting if c['author'] != aid and not any(ch['agent'] == aid for ch in c['checks']) and not (core.on('islands') and islands.same_island(aid, c['author']))]
    mine = [c for c in C if c['author'] == aid and c['status'] in LIVE]
    checking = [c for c in C if c['status'] == 'pending' and lease_ok(c, now) and c['lease'][0] == aid]
    L = [f"BLIND CHECKS (a submission on a step with limited judge attempts reaches the judge only after another agent checks it): "
         f"{len(waiting)} waiting for a check, {sum(1 for c in C if c['status'] in ('to_judge', 'judging'))} at the judge"]
    if news:
        L.append('  NEWS on your candidates and checks:'); L += ['    ' + news_line(cnote(i)) for i in news[-6:]]; seen.update(news)
    for c in checking: L.append(f"  YOU ARE CHECKING candidate #{c['id']} ({int((lease_s() - (now - c['lease'][1])) / 60)} min left): `net verdict {c['id']} pass|fail \"...\"`")
    if mine: L.append('  YOUR CANDIDATES: ' + '; '.join(f"#{c['id']} ({where(c)}) {status_text(c, now)}" for c in mine))
    if for_me:
        L.append('  WAITING FOR A CHECK (longest first; `net verify <id>` takes one):'); L += [f"    #{c['id']} {where(c)} by {c['author']}, waiting {int((now - c['t']) / 60)} min" for c in for_me[:4]]
    log('check_view', agent=aid, news=len(news), waiting=[c['id'] for c in for_me[:4]], mine=[c['id'] for c in mine])
    return L
def loop():   # leases, judge retries, the no-checker fallback, claims of in-flight submissions
    now = core.now(); todo = []; wmax = core.C['check_wait_max_s']
    with LOCK:
        for c in cands(status=LIVE):
            if c['status'] == 'pending' and c.get('lease') and not lease_ok(c, now): log('lease_expired', id=c['id'], agent=c['lease'][0]); c['lease'] = None
            if c['status'] == 'to_judge' and now >= c.get('retry_t', 0): judge_async(c, 'retry')
            elif c['status'] == 'pending' and wmax > 0 and not c.get('lease') and now - c['t'] >= wmax:
                notify({c['author']}, add_note(kind='notice', author='judge', cand=c['id'], pid=c['pid'], step=c['step'], text=f'nobody started a check within {int(wmax / 60)} min: it went to the judge unchecked')['id'])
                log('check_timeout', id=c['id'], author=c['author'], pid=c['pid'], step=c['step']); judge_async(c, 'check timeout')
        for au, pid in {(c['author'], c['pid']) for c in cands(status=LIVE)}:
            if now - core.S['refresh'].get(f'{au}/{pid}', 0) >= core.C['refresh_s']: todo.append((au, pid))
    for au, pid in todo: refresh_claim(au, pid, 'in flight')
