"""Integration tests of netd11 with the real task interface on a mock timing service (the netd10w suite tests/w/test_w.py covers every
w rule; these add what net11 adds or makes switchable): N the netd's own write lease on a non-exclusive interface (algogw --no-claims),
I islands end to end (net11is on algogw --lease), X an ablation by configuration (readers / splits / deal / semantic off: no embedding
request at all), P a restart from state.pkl. Real processes (netd11, algogw, mock timer, fake embedding), the CLI and the task's client.
usage: integ_net11.py SCRATCH ALGOGW NETD11 NETCLI CLIENT"""
import hashlib, hmac, json, os, shutil, signal, socket, subprocess, sys, time, urllib.request, urllib.error
HERE = os.path.dirname(os.path.realpath(__file__)); sys.path.insert(0, HERE)
from fake_embed import FakeEmbedO8
SCR, GWPY, NETD, NETCLI, CLIENT = (os.path.realpath(x) for x in sys.argv[1:6])
PY = '/data/agent-net/venv-sci/bin/python'; SRC = '/data/agent-net/templates/algotune-o5/seed/tasks'; TIMER = os.path.join(HERE, 'mocktimer.py')
RES, PROCS = [], []
def check(name, cond, detail=''):
    RES.append((name, bool(cond))); print(('PASS ' if cond else 'FAIL ') + name + (f'  [{str(detail)[:1200]}]' if detail != '' else ''), flush=True)
def freeport(): s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p
def wait_for(fn, t, step=0.2):
    t0 = time.time()
    while time.time() - t0 < t:
        v = fn()
        if v: return v
        time.sleep(step)
    return None
class Run:
    def __init__(self, name, tasks, count, gwflags, netargs=(), env=None, keep=False):
        self.home = h = f'{SCR}/{name}'; self.name, self.count, self.netargs, self.env = name, count, list(netargs), env or {}
        if not keep:
            shutil.rmtree(h, ignore_errors=True)
            for d in ('kb/net', 'gw', 'logs', 'tasks', 'kb/arcgw', 'open/shared/general'): os.makedirs(f'{h}/{d}')
            for t in tasks: shutil.copytree(f'{SRC}/{t}', f'{h}/tasks/{t}'); os.makedirs(f'{h}/open/shared/{t}', exist_ok=True)
            self.gsec = os.urandom(32).hex(); self.gport = freeport()
            for d in ('gw', 'kb/arcgw'): open(f'{h}/{d}/secret', 'w').write(self.gsec + '\n'); open(f'{h}/{d}/port', 'w').write(str(self.gport))
            self.tp = subprocess.Popen(['python3', '-I', TIMER, f'{h}/timer', '0.1'], stdout=open(f'{h}/logs/timer.log', 'a'), stderr=subprocess.STDOUT); PROCS.append(self.tp)
            wait_for(lambda: os.path.exists(f'{h}/timer/port') and 'mocktimer on' in open(f'{h}/logs/timer.log').read(), 20)
            self.gp = subprocess.Popen(['python3', '-I', GWPY, '--dir', f'{h}/gw', '--port', str(self.gport), '--tasks', f'{h}/tasks', '--timer', f'{h}/timer',
                                        '--run', 'it-' + name, '--records', f'{h}/open/games', '--value'] + [f'{h}/kb/net/cases' if x == 'CASES' else x for x in gwflags], stdout=open(f'{h}/logs/gw.log', 'a'), stderr=subprocess.STDOUT); PROCS.append(self.gp)
            if not wait_for(lambda: 'arcgw on' in open(f'{h}/logs/gw.log').read(), 30): raise SystemExit(open(f'{h}/logs/gw.log').read()[-800:])
            self.nsec = os.urandom(16).hex(); self.nport = freeport(); self.pport = freeport(); self.emb = FakeEmbedO8()
            open(f'{h}/kb/net/secret', 'w').write(self.nsec); open(f'{h}/kb/net/port', 'w').write(str(self.nport))
        self.start()
    def start(self):
        h = self.home; e = {k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'LANG')}; e.update(self.env)
        cmd = [PY, '-I', NETD, '--home', h, '--name', self.name, '--count', str(self.count), '--port', str(self.nport), '--embed', f'http://127.0.0.1:{self.emb.port}',
               '--direction', 'max', '--check', 'auto', '--gw-proxy-port', str(self.pport)] + self.netargs
        self.np = subprocess.Popen(cmd, stdout=open(f'{h}/logs/net.log', 'a'), stderr=subprocess.STDOUT, cwd=h, env=e); PROCS.append(self.np)
        if not wait_for(lambda: open(f'{h}/logs/net.log').read().count(' on 127.0.0.1:') > getattr(self, 'starts', 0), 40): raise SystemExit(open(f'{h}/logs/net.log').read()[-800:])
        self.starts = getattr(self, 'starts', 0) + 1; time.sleep(0.8)
    def stop_netd(self): self.np.send_signal(signal.SIGTERM); self.np.wait(10)
    def tok(self, ag): return hmac.new(self.gsec.encode(), ag.encode(), hashlib.sha256).hexdigest()
    def net(self, ag, cmd, **args):
        tok = hmac.new(self.nsec.encode(), ag.encode(), hashlib.sha256).hexdigest()
        r = urllib.request.Request(f'http://127.0.0.1:{self.nport}/', data=json.dumps({'cmd': cmd, 'args': args}).encode(), headers={'content-type': 'application/json', 'X-Net-Agent': ag, 'X-Net-Token': tok})
        try: return json.load(urllib.request.urlopen(r, timeout=60))['text']
        except urllib.error.HTTPError as e: return json.load(e).get('text', str(e))
    def gate(self, ag):
        tok = hmac.new(self.nsec.encode(), ag.encode(), hashlib.sha256).hexdigest()
        return json.load(urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{self.nport}/gate', data=b'', headers={'X-Net-Agent': ag, 'X-Net-Token': tok}), timeout=60))['ok']
    def nc(self, ag, *argv):
        tok = hmac.new(self.nsec.encode(), ag.encode(), hashlib.sha256).hexdigest()
        p = subprocess.run(['python3', '-I', NETCLI, *argv], capture_output=True, text=True, cwd=self.home, timeout=120,
                           env={'PATH': '/usr/bin:/bin', 'NET_URL': f'http://127.0.0.1:{self.nport}/', 'NET_AGENT': ag, 'NET_TOKEN': tok})
        return p.stdout + p.stderr
    def cli(self, ag, *argv):
        p = subprocess.run(['python3', '-I', CLIENT, *argv], capture_output=True, text=True, cwd=self.home, timeout=120,
                           env={'PATH': '/usr/bin:/bin', 'ARCGW_URL': f'http://127.0.0.1:{self.pport}', 'ARCGW_AGENT': ag, 'ARCGW_TOKEN': self.tok(ag)})
        return p.stdout + p.stderr
    def submit(self, ag, task, tag):
        f = f'{self.home}/sol_{ag}_{hashlib.sha256(tag.encode()).hexdigest()[:8]}.py'
        open(f, 'w').write(f"class Solver:\n    def solve(self, problem, **kwargs):\n        return None  {tag}\n"); return self.cli(ag, 'submit', task, f)
    def events(self, ev=None): return [e for e in (json.loads(l) for l in open(f'{self.home}/kb/net/events.jsonl') if l.strip()) if ev is None or e['ev'] == ev]
    def timer_reqs(self): p = f'{self.home}/timer/requests.jsonl'; return [l for l in open(p) if l.strip()] if os.path.exists(p) else []
ENV = {'NETD_W_TICK_S': '0.5', 'NETD_W_STAFF_S': '1', 'NETD_IS_TICK_S': '0.5', 'NETD_IS_PROPOSE_S': '60', 'NETD_IS_SYNTH_S': '30', 'NETD_LEASE_S': '30'}
os.makedirs(SCR, exist_ok=True)
try:
    print('== N: the netd keeps the write lease where the task interface has no claims (algogw --no-claims)')
    R = Run('n', ['pagerank', 'kmeans', 'convolve_1d'], 3, ['--no-claims', '--reverify'], ['--set', 'deal=false'], ENV)
    for a in ('x1', 'x2'): R.gate(a)
    o = R.nc('x1', 'take', 'pagerank'); check('N1 `net take` on a non-exclusive interface: the netd grants the write lease', o.startswith('ok: you write pagerank'), o)
    v = R.net('x1', 'view'); check('N2 the view: YOU WRITE pagerank (the netd\'s lease shown like the interface\'s)', 'YOU WRITE pagerank (lease until' in v, v[:400])
    n0 = len(R.timer_reqs()); o = R.submit('x2', 'pagerank', '# SPEED=3')
    check('N3 a delivery by a non-writer is refused in the pass-through, worded, NOT timed', 'is written by x1' in o and 'Your code was not timed' in o and len(R.timer_reqs()) == n0, o)
    o = R.submit('x1', 'pagerank', '# SPEED=3'); check('N4 the writer\'s delivery is timed and judged', 'ACCEPTED' in o.upper() and len(R.timer_reqs()) == n0 + 1, o)
    o = R.submit('x2', 'kmeans', '# SPEED=2'); check('N5 a delivery to a free item without a lease: refused with `net take`', 'free now' in o and 'net take kmeans' in o, o)
    ok = wait_for(lambda: [e for e in R.events('lease_end') if e['item'] == 'pagerank'], 50)
    check('N6 the netd\'s lease lapses without judged deliveries (here 30 s) and its end is logged', ok and ok[0]['how'] == 'expired', ok)

    print('== I: islands end to end (net11is on algogw --lease)')
    TS = ['pagerank', 'kmeans', 'convolve_1d', 'lu_factorization']
    R = Run('i', TS, 6, ['--lease', '60', '--lease-cap', '2', '--cases', 'CASES', '--reverify'], ['--config', 'net11is'], ENV)
    g = [R.gate(a) for a in ('o1', 'o2', 'o3', 'f1', 'f2')]
    check('I1 the opening: the first 3 agents are released as openers, the others wait', g == [True, True, True, False, False] and len([e for e in R.events('gate_open') if e.get('role') == 'opener']) == 3, g)
    v = R.net('o1', 'view'); check('I2 an opener gets the OPENING text once (with the sub-goal ids) and is masked from the other openers', 'OPENING — you are one of the 3' in v and 'pagerank' in v, v[:300])
    P = json.dumps({'blocks': [{'title': 'graphs and clustering', 'deliverables': ['pagerank', 'kmeans'], 'share': 0.5},
                               {'title': 'linear algebra and signals', 'deliverables': ['convolve_1d', 'lu_factorization'], 'share': 0.5}]})
    open(f'{R.home}/split.json', 'w').write(P)
    o1 = R.nc('o1', 'split', '--file', 'split.json'); o2 = R.nc('o2', 'split', '--file', 'split.json'); o3 = R.nc('o3', 'split', '--file', 'split.json')
    check('I3 proposals counted; the last proposer writes the final split', 'Proposals in: 1 of 3' in o1 and 'yours was the last' in o3, (o1, o3))
    o = R.nc('o3', 'split', '--file', 'split.json'); check('I4 the synthesiser\'s split is final: 2 islands', 'the split is final: 2 islands' in o, o)
    gf = R.gate('f1'); own = next((e['island'] for e in R.events('island_member') if e['agent'] == 'f1'), None)
    check('I5 after the split the gate fills an island with room', gf and own in ('I1', 'I2'), (gf, own))
    other = 'convolve_1d' if own == 'I1' else 'pagerank'
    o = R.nc('f1', 'take', other); c = R.cli('f1', 'claim', other)
    check('I6 a lease on another island\'s sub-goal is refused (net take and the task tool\'s claim): take its ask or join it', 'belongs to island' in o and 'belongs to island' in c, (o, c))
    check('I7 is_report\'s events: split_propose, split_synth, split_final, island_create, island_member, island_redirect',
          all(R.events(x) for x in ('split_propose', 'split_synth', 'split_final', 'island_create', 'island_member', 'island_redirect')))

    print('== X: an ablation is a configuration (readers, splits, deal, semantic off)')
    R = Run('x', ['pagerank', 'kmeans'], 3, ['--lease', '60', '--cases', 'CASES', '--reverify'], ['--set', 'readers=false', '--set', 'splits=false', '--set', 'deal=false', '--set', 'semantic=false'], ENV)
    for a in ('y1', 'y2', 'y3'): R.gate(a)
    log = open(f'{R.home}/logs/net.log').read()
    check('X1 the start line names the switches', 'readers=off splits=off deal=off' in log and 'semantic=off' in log, log[-300:])
    R.nc('y1', 'take', 'pagerank'); o = R.nc('y2', 'verify', 'pagerank'); s = R.nc('y2', 'split', 'pagerank', '--file', '/dev/null')
    check('X2 removed by configuration: reader work and splits are not commands; no deals at release', 'unknown command' in s and not R.events('deal') and 'is not a candidate' in o, (o, s))
    R.nc('y1', 'post', 'finding', 'the inner loop is the cost'); R.nc('y2', 'search', 'inner loop'); R.nc('y2', 'doing', 'kmeans speed')
    check('X3 no embedding request at all when no module needs vectors', R.emb.requests == 0 and not R.events('embed'), R.emb.requests)

    print('== P: a restart keeps the state')
    R = Run('p', ['pagerank', 'kmeans'], 3, ['--lease', '120', '--cases', 'CASES', '--reverify'], ['--set', 'deal=false'], ENV)
    for a in ('z1', 'z2'): R.gate(a)
    R.nc('z1', 'take', 'pagerank'); R.nc('z1', 'post', 'finding', 'a finding before the restart'); R.nc('z2', 'queue', 'pagerank'); time.sleep(31)
    R.stop_netd(); R.start(); v = R.net('z1', 'view')
    check('P1 after a restart: state restored (the post, the lease, the queue)', 'restored state' in open(f'{R.home}/logs/net.log').read() and 'YOU WRITE pagerank' in v and 'queue: z2' in v
          and 'a finding before the restart' in R.net('z2', 'show', id=1), v[:600])
    bad = []
    for n in ('n', 'i', 'x', 'p'): bad += [e for e in (json.loads(l) for l in open(f'{SCR}/{n}/kb/net/events.jsonl')) if e['ev'] in ('error', 'bg_error')]
    check('Z no netd error / bg_error events', not bad, bad[:3])
finally:
    for p in PROCS:
        if p.poll() is None: p.send_signal(signal.SIGTERM)
    print(f"\n{sum(ok for _, ok in RES)}/{len(RES)} passed")
