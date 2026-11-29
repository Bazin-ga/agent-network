"""Test harness for net11's unit tests: a temporary run home, a fake clock, an in-process mock task interface (an AlgoTune-like
gateway in claims mode with leases, cases, re-verify; or non-exclusive; or ARC-like pilots), no background threads, no embedding
unless a test starts the fake one. Usage: h = Harness(config overrides, mode='lease'|'nx'|'pilot'); h.net(agent, cmd, **args)."""
import hashlib, hmac, json, os, re, shutil, sys, tempfile, threading, types, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from net11 import core, config, gateway, embed, netd11


IFACE = {'items': 'games', 'item': 'game', 'progress': 'levels', 'progress_max': 'win_levels', 'holder': 'pilot', 'metric': 'speedup', 'unit': 'x',
         'done': ['WIN', 'CLOSED'], 'sep': '-'}   # the mock's self-description (as the run's gateways send it in /state)


class MockGW:   # the task interface: /state, /api (games, view, claim, release, note, submit), admin /lease /versions /reverify /checkcases
    def __init__(self, tasks, mode, clock, lease_s=1200, cap=2):
        self.mode, self.clock, self.lease_s, self.cap = mode, clock, lease_s, cap
        self.g = {k: {'game': k, 'tags': ['t'], 'pilot': None, 'levels': 0, 'win_levels': None, 'state': 'OPEN', 'actions': 0, 'handoff_note': '', 'value': 1.0,
                      'best': 1.0, 'versions': [], 'lease_until': None, 'noacc': 0, 'cases': 0, 'act_t': 0} for k in tasks}
        self.secret = 'gsec'; self.log = []; self.case_ok = True; self.reverify_ok = True
        gw = self
        class Hd(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _out(self, code, d):
                b = json.dumps(d).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                if u.path == '/state': return self._out(200, {'games': [gw.summary(k) for k in gw.g], 'interface': IFACE})
                if u.path == '/versions' and gw.mode != 'pilot':
                    k = urllib.parse.parse_qs(u.query)['game'][0]; G = gw.g[k]
                    return self._out(200, {'supported': True, 'current': G['levels'], 'current_ref': f'{k}@{G["levels"]}', 'versions': G['versions']})
                self._out(404, {'error': 'unknown path'})
            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0); d = json.loads(self.rfile.read(n) or b'{}')
                if self.path == '/api':
                    ag = self.headers.get('X-Agent'); ok = hmac.compare_digest(hmac.new(gw.secret.encode(), ag.encode(), hashlib.sha256).hexdigest(), self.headers.get('X-Token') or '')
                    return self._out(200, gw.api(ag, d) if ok or ag == 'netd' else {'error': 'bad token'})
                if self.path == '/lease' and gw.mode == 'lease': return self._out(200, gw.lease(d))
                if self.path == '/reverify' and gw.mode != 'pilot': return self._out(200, gw.reverify(d))
                if self.path == '/checkcases' and gw.mode == 'lease': return self._out(200, {'ok': gw.case_ok, 'error': None if gw.case_ok else 'the reference fails case 1'})
                self._out(404, {'error': 'unknown path'})
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), Hd); self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
    def live_pilot(self, G):
        if self.mode == 'lease' and G['pilot'] and G['lease_until'] and self.clock() > G['lease_until']: G['pilot'] = None; G['lease_until'] = None
        if self.mode == 'pilot' and G['pilot'] and self.clock() - G['act_t'] > 900: G['pilot'] = None
        return G['pilot']
    def summary(self, k):
        G = self.g[k]; self.live_pilot(G)
        s = {x: G[x] for x in ('game', 'tags', 'pilot', 'levels', 'win_levels', 'state', 'actions', 'handoff_note', 'value')}
        if self.mode == 'lease': s.update(lease_until=G['lease_until'], lease_noacc=G['noacc'], cases=G['cases'], version=f'{k}@{G["levels"]}')
        if self.mode == 'nx': s['exclusive'] = False
        return s
    def api(self, ag, d):
        k, cmd = d.get('game'), d.get('cmd'); self.log.append((ag, cmd, k))
        if cmd in ('games', 'status'): return {'games': [self.summary(x) for x in self.g]}
        G = self.g.get(k)
        if G is None: return {'error': f'unknown game {k}'}
        p = self.live_pilot(G)
        if cmd == 'view': return {'game': k, 'owner': p, 'version': f'{k}@{G["levels"]}', 'description': 'd', 'steps': [{'index': 0, 'solved': False, 'attempts_left': None}]}
        if cmd == 'claim':
            if self.mode == 'nx': return {'ok': True}
            if p and p != ag: return {'error': f'{k} is held by {p}'}
            if any(self.live_pilot(x) == ag for x in self.g.values() if x is not G): return {'error': 'you hold another task'}
            G['pilot'] = ag; G['act_t'] = self.clock()
            if self.mode == 'lease' and not G['lease_until']: G['lease_until'] = self.clock() + self.lease_s; G['noacc'] = 0
            return {'ok': True, 'game': k}
        if cmd in ('release', 'note'):
            if self.mode != 'nx' and p != ag: return {'error': f'you do not hold {k}'}
            G['handoff_note'] = d.get('note') or G['handoff_note']
            if cmd == 'release' and self.mode != 'nx': G['pilot'] = None; G['lease_until'] = None
            return {'ok': True}
        if cmd in ('act', 'reset'):
            if p != ag: return {'error': f'{k} is piloted by {p}'}
            G['act_t'] = self.clock(); return {'ok': True}
        if cmd == 'submit':
            if self.mode != 'nx' and p != ag: return {'error': f'you do not hold {k}' + (f'; {k} is held by {p}' if p else ''), 'writer': p}
            m = re.search(r'SPEED=([0-9.]+)', d.get('code') or ''); sp = float(m.group(1)) if m else 1.0; G['actions'] += 1; G['act_t'] = self.clock()
            acc = sp > G['best'] * 1.02
            if acc:
                G['best'] = sp; G['levels'] += 1; G['value'] = 1 / max(sp, 1)
                G['versions'].append({'v': G['levels'], 'ref': f'{k}@{G["levels"]}', 'agent': ag, 'speedup': sp, 't': self.clock()})
            if self.mode == 'lease':
                G['noacc'] = 0 if acc else G['noacc'] + 1
                if G['noacc'] <= self.cap: G['lease_until'] = max(G['lease_until'] or 0, self.clock() + self.lease_s)
            return {'correct': acc, 'valid': True, 'speedup': sp, 'levels': G['levels'], 'why': ('accepted' if acc else 'valid but not accepted') + f' {sp}x'}
        return {'error': f'unknown command {cmd}'}
    def lease(self, d):
        G = self.g[d['game']]
        if d['op'] == 'grant':
            if self.live_pilot(G) and G['pilot'] != d['agent']: return {'error': f"{d['game']} is held by {G['pilot']}"}
            G['pilot'] = d['agent']; G['lease_until'] = self.clock() + self.lease_s; G['noacc'] = 0; return {'ok': True}
        if d['op'] == 'renew':   # (2026-11-19, ctxrot-prep) the writer's lease from now, as the run's interfaces that keep leases do
            if self.live_pilot(G) != d['agent']: return {'error': f"{d['agent']} does not hold {d['game']}"}
            G['lease_until'] = max(G['lease_until'] or 0, self.clock() + self.lease_s); return {'ok': True}
        if d['op'] == 'end' and G['pilot'] == d['agent']: G['pilot'] = None; G['lease_until'] = None; G['handoff_note'] = d.get('note') or G['handoff_note']
        return {'ok': True}
    def reverify(self, d):
        G = self.g[d['game']]; v = d['version']
        if self.reverify_ok: return {'ok': True, 'reason': 'still valid'}
        for x in G['versions']:
            if x['v'] == v: x['state'] = 'rolled back: fails'
        return {'ok': False, 'reason': 'fails the hidden problems', 'current_ref': f"{d['game']}@{v - 1}", 'best': 1.0}


class Harness:
    def __init__(self, sets=None, mode='lease', tasks=('t1', 't2', 't3'), count=4, name='net11'):
        self.t = [1_800_000_000.0]; clk = lambda: self.t[0]
        self.home = tempfile.mkdtemp(prefix='net11t-'); h = self.home
        for d in ('kb/net', 'gw', 'open/shared/general', 'results'): os.makedirs(f'{h}/{d}', exist_ok=True)
        open(f'{h}/kb/net/secret', 'w').write('nsec'); self.gw = MockGW(tasks, mode, clk)
        open(f'{h}/gw/port', 'w').write(str(self.gw.port)); open(f'{h}/gw/secret', 'w').write(self.gw.secret)
        core.clock = clk
        a = netd11.args(['--home', h, '--name', 'unit', '--count', str(count), '--port', '0', '--embed', 'none', '--direction', 'max', '--config', name]
                        + sum((['--set', f'{k}={json.dumps(v)}'] for k, v in (sets or {}).items()), []))
        a.threads = False
        netd11.start(a)
    def tick(self, s): self.t[0] += s; gateway.refresh()
    def net(self, ag, cmd, **args): return core.handle(ag, cmd, args)
    def gate(self, ag):
        with core.LOCK: return __import__('net11.staffing', fromlist=['x']).gate(ag)
    def events(self, ev=None):
        return [e for e in map(json.loads, open(f'{self.home}/kb/net/events.jsonl')) if ev is None or e['ev'] == ev]
    def tool(self, ag, d):   # a request of the task's own tool through the pass-through (hooks), as the agent
        rq = types.SimpleNamespace(agent=ag, cmd=d.get('cmd', ''), item=str(d.get('game') or ''), d=d, state={}, path='/api')
        for hk in gateway.HOOKS:
            pre = getattr(hk, 'pre', None); out = pre(rq) if pre else None
            if out is not None: return out
        rep = self.gw.api(ag, d); data = json.dumps(rep).encode()
        for hk in gateway.HOOKS:
            post = getattr(hk, 'post', None)
            if post: data = post(rq, 200, data)
        for hk in gateway.HOOKS:
            done = getattr(hk, 'done', None)
            if done: done(rq)
        return json.loads(data)
    def close(self):
        self.gw.srv.shutdown(); shutil.rmtree(self.home, ignore_errors=True)
