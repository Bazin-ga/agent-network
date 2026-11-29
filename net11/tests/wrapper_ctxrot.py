"""wrapper_ctxrot.py NEW_ROOT OLD_ROOT WORK (ctxrot-prep, 2026-11-19; run by hand, ~4 min, $0) — bin/claude's side of net12's fresh context
for a new item, on real bash with a FAKE session: NEW_ROOT / OLD_ROOT are coral-exp copies (the change / the package as found); WORK an empty
scratch directory (never /tmp). Each side's bin/claude is copied with its env.sh line pointing at a test env.sh (RUNS = WORK/runs, CX = the
side's root, CLAUDE_BIN = a fake session); a fake `bwrap` first on PATH runs the command after `--` directly (no sandbox); a fake netd (HTTP,
in this process) answers /gate, `net view` and POST /ctx and records them; the launcher runs in its own process group, as under CORAL.
The fake session (FAKE_PLAN): appends assistant turns with the planned context to its transcript (CLAUDE_CONFIG_DIR/projects/p/<sid>.jsonl),
writes the note a handoff prompt names, runs for run_s seconds unless interrupted (SIGINT: exit 130) and logs every invocation.
  E1-E3 (no mark) the old and the new launcher, with no RUN/kb/ctxrot (every ARCH but net12) AND the new one with RUN/kb/ctxrot but no mark:
        identical invocations (arguments, prompts with the run's paths normalised), rotation.log lines (timestamps / session ids normalised) and
        exit codes: a plain session, a size rotation (> ROT at the start), a HARD watchdog interrupt (at 60 s)
  S1    a mark during the session, context above the threshold -> interrupted within ~15 s; the restart rotates with the new-item prompts
        (handoff names the item, CTX, NOTE; the fresh session opens with the fresh text, the note, the view, then the restart's prompt);
        /ctx measure rotate + fresh; rotation.log mark + rotated (new-item ...) lines
  S2    a mark, context below -> no interrupt, the session runs to its end; decision below
  S3    a mark between sessions, the resumed session above -> rotated at the start, no interrupt
  S4    a mark with rotate=false (the netd's gap) above the threshold -> no interrupt; decision gap
  S5    a mark before a first session (no session to resume) -> decision fresh; nothing rotated
  S6    a first session that has not written a turn yet, an older long transcript in the config dir -> context 0, below (not the old one)"""
import hashlib, hmac, json, os, re, shutil, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
NEW, OLD, WORK = (os.path.realpath(x) for x in sys.argv[1:4])
SECRET = 'wtest-secret'; PROMPT0 = 'Session resumed. Continue evolving your solutions where you left off.'
RES = []
def check(name, ok, info=''):
    RES.append((name, bool(ok))); print(f"{'PASS' if ok else 'FAIL'} {name}" + (f' -- {info}' if info else ''), flush=True)

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, re, signal, sys, time, uuid
a = sys.argv[1:]; pl = json.load(open(os.environ['FAKE_PLAN'])); cfg = os.environ['CLAUDE_CONFIG_DIR']
def opt(k): return a[a.index(k) + 1] if k in a else None
p = opt('-p') or ''; sid = opt('--resume')
kind = 'handoff' if p.startswith('CONTEXT ROTATION') else 'fresh' if p.startswith('[Context rotation]') else 'session'
me = sid or str(uuid.uuid4()); d = os.path.join(cfg, 'projects', 'p'); os.makedirs(d, exist_ok=True); f = os.path.join(d, me + '.jsonl')
def log(**kw):
    with open(os.environ['FAKE_LOG'], 'a') as fh: fh.write(json.dumps(dict(t=round(time.time(), 2), kind=kind, sid=me, resume=sid, args=a, **kw)) + '\n')
def turn(n):
    with open(f, 'a') as fh: fh.write(json.dumps({'type': 'assistant', 'message': {'usage': {'input_tokens': 10, 'cache_read_input_tokens': n - 10, 'cache_creation_input_tokens': 0}}}) + '\n')
def stop(*_): log(event='interrupted'); sys.exit(130)
signal.signal(signal.SIGINT, stop)
log(event='start')
if kind == 'handoff':
    m = re.search(r'`([^`]*note-\d+\.md)`', p)
    if m and pl.get('note', True): open(m.group(1), 'w').write('# note\nitem notes: what I know that applies.\n')
    turn(pl.get('ctx_handoff', 1000)); log(event='end'); sys.exit(0)
time.sleep(pl.get('first_turn_delay', 0))
turn(pl.get('ctx_fresh', 30000) if kind == 'fresh' else pl.get('ctx', 50000))
t0 = time.time()
while time.time() - t0 < pl.get('run_s', 3):
    if pl.get('grow_at') and time.time() - t0 >= pl['grow_at'] and not pl.get('_grown'): pl['_grown'] = 1; turn(pl['grow_to'])
    time.sleep(0.2)
log(event='end')
'''
FAKE_BWRAP = r'''#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]; i = a.index('--'); pre, post = a[:i], a[i + 1:]
j = 0
while j < len(pre):
    if pre[j] == '--setenv': os.environ[pre[j + 1]] = pre[j + 2]; j += 3; continue
    if pre[j] == '--chdir': os.chdir(pre[j + 1]); j += 2; continue
    j += 1
cmd = post[4:]   # bash -c INNER _ CMD ARGS...
os.execv(cmd[0], cmd)
'''


class Netd:
    def __init__(self):
        self.req = []; me = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'); ag = self.headers.get('X-Net-Agent', '')
                ok = hmac.compare_digest(hmac.new(SECRET.encode(), ag.encode(), hashlib.sha256).hexdigest(), self.headers.get('X-Net-Token', ''))
                me.req.append((round(time.time(), 2), self.path, ag, ok, b))
                if self.path.startswith('/gate'): out = {'ok': True, 'wave': 0}
                elif self.path == '/ctx': out = {'ok': True, 'lease': 'renewed'} if b.get('op') == 'fresh' else {'ok': True}
                else: out = {'text': 'VIEW-TEXT: you write t7 (lease until 12:00 UTC)'} if b.get('cmd') == 'view' else {'text': 'error'}
                d = json.dumps(out).encode(); self.send_response(200 if ok else 403); self.send_header('Content-Length', str(len(d))); self.end_headers(); self.wfile.write(d)
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H); self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
    def ctx(self): return [r[4] for r in self.req if r[1] == '/ctx']
    def close(self): self.srv.shutdown()


def side_bin(side, root):
    d = f'{WORK}/{side}'; os.makedirs(f'{d}/bin', exist_ok=True)
    open(f'{d}/env.sh', 'w').write(f"CX={root}\nRUNS={WORK}/runs\nCORAL=/data/agent-net/coral\nCLAUDE_BIN={WORK}/fake/claude\nDS_MODEL=fake\n"
                                   f"PYSCI=/data/agent-net/venv-sci/bin/python\nSB_PATH=/run/coral/bin:/usr/bin:/bin\nTMUXL=wtest\n")
    s = open(f'{root}/bin/claude').read(); a = '. /data/agent-net/coral-exp/env.sh\n'
    assert s.count(a) == 1; open(f'{d}/bin/claude', 'w').write(s.replace(a, f'. {d}/env.sh\n')); os.chmod(f'{d}/bin/claude', 0o755)
    return f'{d}/bin/claude'


def make_run(name, netd, ctxrot, rot='350000 600000'):
    R = f'{WORK}/runs/{name}'; shutil.rmtree(R, ignore_errors=True)
    WT = f'{R}/results/{name}/agents/a1'
    for x in (WT, f'{R}/results/{name}/.coral/public', f'{R}/results/{name}/repo/.git', f'{R}/kb/net', f'{R}/sock/tap', f'{R}/logs'): os.makedirs(x, exist_ok=True)
    open(f'{WT}/.coral_agent_id', 'w').write('a1'); open(f'{R}/kb/arch.txt', 'w').write('net12\n'); open(f'{R}/kb/count', 'w').write('1\n')
    open(f'{R}/kb/net/port', 'w').write(f'{netd.port}\n'); open(f'{R}/kb/net/secret', 'w').write(SECRET + '\n'); open(f'{R}/kb/rotation', 'w').write(rot + '\n')
    if ctxrot: os.makedirs(f'{R}/kb/ctxrot')
    return R, WT


def transcript(WT, sid, ctx, age_s=0):
    d = f'{WT}/.claude-home/projects/p'; os.makedirs(d, exist_ok=True); f = f'{d}/{sid}.jsonl'
    open(f, 'w').write(json.dumps({'type': 'assistant', 'message': {'usage': {'input_tokens': ctx, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}}}) + '\n')
    if age_s: t = time.time() - age_s; os.utime(f, (t, t))


def mark(R, seq, item='t7', rotate=True, tokens=200000):
    d = f'{R}/kb/ctxrot/a1'; os.makedirs(d, exist_ok=True)
    open(f'{d}/mark.tmp', 'w').write(json.dumps({'seq': seq, 't': round(time.time(), 2), 'item': item, 'via': 'take', 'tokens': tokens, 'gap_s': 900, 'rotate': rotate}) + '\n')
    os.replace(f'{d}/mark.tmp', f'{d}/mark')


def launch(bin_, WT, R, plan, resume=None, prompt=PROMPT0, tag='x'):
    pf = f'{R}/fake-plan-{tag}.json'; json.dump(plan, open(pf, 'w'))
    args = [bin_, '-p', prompt] + (['--resume', resume] if resume else []) + ['--output-format', 'stream-json', '--verbose', '--permission-mode', 'auto']
    env = {'PATH': f'{WORK}/fake:/usr/bin:/bin', 'FAKE_PLAN': pf, 'FAKE_LOG': f'{R}/fake.log', 'HOME': WORK, 'LANG': 'C.UTF-8'}
    return subprocess.Popen(args, cwd=WT, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=open(f'{R}/launcher-{tag}.err', 'w'))


def fake_log(R): return [json.loads(l) for l in open(f'{R}/fake.log')] if os.path.exists(f'{R}/fake.log') else []
def rlog(WT):
    p = f'{WT}/.claude-home/handoff/rotation.log'
    return [l.rstrip('\n') for l in open(p)] if os.path.exists(p) else []
def norm_inv(R, inv):   # an invocation, comparable across runs: paths of the run and session ids normalised
    out = []
    for e in inv:
        s = json.dumps([e['kind'], e['event'], e.get('resume') is not None, e['args']]).replace(R, '<R>').replace(os.path.basename(R), '<NAME>')
        out.append(re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', '<SID>', s))
    return out
def norm_rl(lines): return [re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|sid-\w+', '<SID>', l[21:]) for l in lines]


def equivalence():
    sides = [('old', BINS['old'], False), ('new', BINS['new'], False), ('new+dir', BINS['new'], True)]
    cases = {'E1 plain session': dict(plan={'ctx': 50000, 'run_s': 2}, pre=None),
             'E2 size rotation (> ROT at the start)': dict(plan={'ctx': 40000, 'run_s': 2}, pre=400000),
             'E3 HARD watchdog (interrupt at 60 s)': dict(plan={'ctx': 700000, 'run_s': 80}, pre=None)}
    for cname, c in cases.items():
        got = {}; procs = []
        for sname, b, d in sides:
            nd = Netd(); R, WT = make_run(f"e{cname[1]}-{sname.replace('+', '')}", nd, d)
            if c['pre']: transcript(WT, 'sid-e', c['pre'])
            t = time.time(); p = launch(b, WT, R, c['plan'], resume='sid-e' if c['pre'] else None, tag='e')
            procs.append((sname, nd, R, WT, p, t))
        for sname, nd, R, WT, p, t in procs:
            rc = p.wait(timeout=200); dt = time.time() - t
            got[sname] = (rc, norm_inv(R, fake_log(R)), norm_rl(rlog(WT)), [r[1] for r in nd.req], round(dt))
            nd.close()
        o = got['old']
        for sname in ('new', 'new+dir'):
            same = got[sname][:4] == o[:4]
            check(f'{cname}: {sname} = old', same, '' if same else json.dumps({'old': o, sname: got[sname]})[:1500])
        print(f'  {cname}: rc {o[0]}, {len(o[1])} invocation events, rotation.log {o[2]}, netd requests {o[3]}, seconds ' + str({k: v[4] for k, v in got.items()}))


def scenarios():
    b = BINS['new']
    # S1: a mark during the session, above -> interrupt; the restart rotates with the new-item prompts
    nd = Netd(); R, WT = make_run('s1', nd, True); transcript(WT, 'sid-a', 250000)
    p = launch(b, WT, R, {'ctx': 250000, 'run_s': 60}, resume='sid-a', tag='1'); time.sleep(3); tm = time.time(); mark(R, 1)
    rc = p.wait(timeout=60); ti = [e['t'] for e in fake_log(R) if e['event'] == 'interrupted']
    check('S1 interrupted after the mark', rc != 0 and ti and ti[0] - tm <= 17, f'rc {rc}, {round(ti[0] - tm, 1) if ti else None} s after the mark')
    rl = rlog(WT); pend = os.path.exists(f'{R}/kb/ctxrot/a1/pending')
    check('S1 rotation.log mark line -> rotate', any(re.search(r' mark 1 t7 via take: context 250000 > 200000 \(session\) -> rotate', l) for l in rl), rl)
    check('S1 pending written, /ctx measure rotate', pend and nd.ctx() and nd.ctx()[0] == {'op': 'measure', 'seq': 1, 'item': 't7', 'ctx': 250000, 'decision': 'rotate', 'where': 'session'}, nd.ctx())
    p = launch(b, WT, R, {'ctx': 250000, 'ctx_fresh': 30000, 'run_s': 2}, resume='sid-a', tag='1b'); rc2 = p.wait(timeout=90)
    L = fake_log(R); ho = [e for e in L if e['kind'] == 'handoff' and e['event'] == 'start']; fr = [e for e in L if e['kind'] == 'fresh' and e['event'] == 'start']
    hp = ho[0]['args'][ho[0]['args'].index('-p') + 1] if ho else ''
    check('S1 handoff: resumes the session, new-item prompt (item, context, note path), --max-turns 8',
          ho and ho[0]['resume'] == 'sid-a' and hp.startswith('CONTEXT ROTATION. You have just started on t7') and 'about 250K tokens' in hp
          and f'{WT}/.claude-home/handoff/note-1.md' in hp and '--max-turns' in ho[0]['args'], hp[:300])
    fp = fr[0]['args'][fr[0]['args'].index('-p') + 1] if fr else ''
    check('S1 fresh session: no --resume; opens with the fresh text, the lease line, the note, the view, then the restart prompt',
          fr and fr[0]['resume'] is None and fp.startswith('[Context rotation] You had just started on t7') and 'You still hold t7: continue on it.' in fp
          and 'item notes: what I know that applies.' in fp and 'YOUR VIEW NOW (`net view`):\nVIEW-TEXT: you write t7' in fp and fp.endswith('\n---\n\n' + PROMPT0)
          and '--permission-mode' not in fr[0]['args'], fp[:600])
    rl = rlog(WT)
    check('S1 rotation.log rotated (new-item ...) note written', any(re.search(r' rotated sid-a \(new-item t7, context 250000 > 200000 tokens\) note-1 written$', l) for l in rl), rl)
    check('S1 /ctx fresh with the note', nd.ctx()[-1] == {'op': 'fresh', 'seq': 1, 'item': 't7', 'note': 'written'}, nd.ctx())
    check('S1 state: pending and rotating gone, done = 1, last set', not os.path.exists(f'{R}/kb/ctxrot/a1/pending') and not os.path.exists(f'{R}/kb/ctxrot/a1/rotating')
          and open(f'{R}/kb/ctxrot/a1/done').read().strip() == '1' and os.path.exists(f'{R}/kb/ctxrot/a1/last'))
    check('S1 every netd request carried the agent token', all(r[3] for r in nd.req), [r[:4] for r in nd.req])
    print('  S1 rotation.log:\n    ' + '\n    '.join(rl)); nd.close()
    # S2: below
    nd = Netd(); R, WT = make_run('s2', nd, True); transcript(WT, 'sid-b', 120000)
    p = launch(b, WT, R, {'ctx': 120000, 'run_s': 25}, resume='sid-b', tag='2'); time.sleep(3); mark(R, 1); rc = p.wait(timeout=60)
    L = fake_log(R)
    check('S2 below: no interrupt, the session ran to its end', rc == 0 and not any(e['event'] == 'interrupted' for e in L) and any(e['event'] == 'end' for e in L), rc)
    check('S2 decision below (rotation.log, /ctx), done = 1', any(' -> below' in l and 'context 120000 <= 200000 (session)' in l for l in rlog(WT))
          and nd.ctx() == [{'op': 'measure', 'seq': 1, 'item': 't7', 'ctx': 120000, 'decision': 'below', 'where': 'session'}]
          and open(f'{R}/kb/ctxrot/a1/done').read().strip() == '1', (rlog(WT), nd.ctx())); nd.close()
    # S3: a mark between sessions, the resumed session above -> rotated at the start
    nd = Netd(); R, WT = make_run('s3', nd, True); transcript(WT, 'sid-c', 300000); mark(R, 1, item='t9')
    p = launch(b, WT, R, {'ctx': 300000, 'ctx_fresh': 30000, 'run_s': 2}, resume='sid-c', tag='3'); rc = p.wait(timeout=90)
    L = fake_log(R); rl = rlog(WT)
    check('S3 rotated at the start: handoff (t9) then a fresh session, no interrupt',
          [e['kind'] for e in L if e['event'] == 'start'] == ['handoff', 'fresh'] and not any(e['event'] == 'interrupted' for e in L)
          and any(' mark 1 t9 via take: context 300000 > 200000 (start) -> rotate' in l for l in rl)
          and any('rotated sid-c (new-item t9, context 300000 > 200000 tokens) note-1 written' in l for l in rl), (rl, [e['kind'] for e in L]))
    check('S3 /ctx measure (start) then fresh', [x.get('op') for x in nd.ctx()] == ['measure', 'fresh'] and nd.ctx()[0]['where'] == 'start', nd.ctx()); nd.close()
    # S4: rotate=false (the netd's gap)
    nd = Netd(); R, WT = make_run('s4', nd, True); transcript(WT, 'sid-d', 250000)
    p = launch(b, WT, R, {'ctx': 250000, 'run_s': 22}, resume='sid-d', tag='4'); time.sleep(3); mark(R, 1, rotate=False); rc = p.wait(timeout=60)
    check('S4 gap: no interrupt, decision gap', rc == 0 and any(' -> gap' in l for l in rlog(WT)) and nd.ctx()[0]['decision'] == 'gap', (rc, rlog(WT), nd.ctx())); nd.close()
    # S5: a mark before a first session (nothing to resume)
    nd = Netd(); R, WT = make_run('s5', nd, True); mark(R, 1)
    p = launch(b, WT, R, {'ctx': 25000, 'run_s': 2}, resume=None, tag='5'); rc = p.wait(timeout=60)
    L = fake_log(R)
    check('S5 first session: decision fresh, nothing rotated', rc == 0 and [e['kind'] for e in L if e['event'] == 'start'] == ['session']
          and any('context 0 <= 200000 (start, fresh session) -> fresh' in l for l in rlog(WT)) and nd.ctx()[0]['decision'] == 'fresh', (rlog(WT), nd.ctx())); nd.close()
    # S6: a fresh session that has not written yet; an older long transcript must not count
    nd = Netd(); R, WT = make_run('s6', nd, True); transcript(WT, 'old', 400000, age_s=600)
    p = launch(b, WT, R, {'ctx': 25000, 'run_s': 2, 'first_turn_delay': 22}, resume=None, tag='6'); time.sleep(2); mark(R, 1); rc = p.wait(timeout=60)
    check('S6 no turn yet: context 0 (not the older transcript), below, no interrupt', rc == 0 and any('context 0 <= 200000 (session, no turn yet) -> below' in l for l in rlog(WT)), rlog(WT)); nd.close()


if __name__ == '__main__':
    os.makedirs(f'{WORK}/fake', exist_ok=True)
    for n, s in (('claude', FAKE_CLAUDE), ('bwrap', FAKE_BWRAP)): open(f'{WORK}/fake/{n}', 'w').write(s); os.chmod(f'{WORK}/fake/{n}', 0o755)
    BINS = {'old': side_bin('old', OLD), 'new': side_bin('new', NEW)}
    th = threading.Thread(target=equivalence); th.start()
    scenarios(); th.join()
    n = sum(ok for _, ok in RES); print(f'wrapper_ctxrot: {n}/{len(RES)} passed'); sys.exit(0 if n == len(RES) else 1)
