"""The task interface (mechanism 2): its state, identity-signed and admin requests, and the agents' pass-through (HOOKS: pre = a reply
instead of forwarding, post = the reply after forwarding, done = cleanup). The network knows no task: modules use only NEUTRAL names
(items, item, progress, progress_max, holder, metric); the interface's /state reply carries 'interface' = its own name for each, plus
'unit', 'done', 'sep', and per item (or interface-wide) 'judge': 'hidden' and 'delivery': 'merge'. Translation happens only here."""
import collections, hashlib, hmac, http.client, json, math, os, threading, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler
from . import core

GW = None
NAMES = ('items', 'item', 'progress', 'progress_max', 'holder', 'metric')
WIRE = {}
DECL = {'unit': '', 'sep': None, 'loaded': False, 'delivery': None, 'judge': None}
DONE = ('DONE',)
_sg = {'t': 0.0, 'v': []}
PROJECT = []                   # fn(summaries) -> summaries: views a mechanism adds (the netd's own leases)
HOOKS = []
GLK = collections.defaultdict(threading.Lock)


def init(home):
    global GW
    GW = None; _sg.update(t=0.0, v=[]); PROJECT.clear(); HOOKS.clear(); declare(None); DECL['loaded'] = False
    if os.path.exists(f'{home}/gw/port') and os.path.exists(f'{home}/gw/secret'):
        GW = (open(f'{home}/gw/port').read().strip(), open(f'{home}/gw/secret').read().strip())
def declare(d):
    global WIRE, DONE
    d = d if isinstance(d, dict) else {}
    WIRE = {n: str(d[n]) for n in NAMES if isinstance(d.get(n), str) and d[n]}
    DONE = tuple(d['done']) if isinstance(d.get('done'), list) and d['done'] else ('DONE',)
    DECL.update(unit=str(d.get('unit') or ''), sep=d.get('sep') or None, loaded=True,
                delivery=d.get('delivery') if isinstance(d.get('delivery'), str) else None, judge=d.get('judge') if isinstance(d.get('judge'), str) else None)
def _need():
    if GW and not DECL['loaded']: raw()
def wk(n): _need(); return WIRE.get(n, n)
def unit(): _need(); return DECL['unit']
def base(x): _need(); s = DECL['sep']; return x.split(s)[0] if s else x
def _ren(x, m):
    if isinstance(x, dict): return {m.get(k, k): _ren(v, m) for k, v in x.items()}
    if isinstance(x, list): return [_ren(v, m) for v in x]
    return x
def inbound(x): m = {w: n for n, w in WIRE.items() if w != n}; return _ren(x, m) if m else x
def outbound(x): _need(); m = {n: w for n, w in WIRE.items() if w != n}; return _ren(x, m) if m else x
def wire(**kw): return {wk(k): v for k, v in kw.items()}


def refresh(): _sg['t'] = 0.0
def raw():   # the interface's summaries (cached 10 s); a judgment made as '<author>@<item>' has no holder
    if not GW: return []
    if time.time() - _sg['t'] > 10:
        try:
            r = urllib.request.Request(f'http://127.0.0.1:{GW[0]}/state', headers={'X-Admin': GW[1]})
            d = json.load(urllib.request.urlopen(r, timeout=20)); declare(d.get('interface') if isinstance(d, dict) else None)
            v = inbound(d[WIRE.get('items', 'items')])
            for g in v:
                if g.get('holder') and '@' in str(g['holder']): g['holder'] = None
            _sg['v'] = v; _sg['t'] = time.time()
        except Exception as e:
            with core.LOCK: core.log('bg_error', err=f'subgoals: {e}'[:200])
    return _sg['v']
def subgoals():
    sg = raw()
    for f in PROJECT: sg = f(sg)
    return sg
def cached(): return _sg['v']
def sub_value(g):
    v = (g or {}).get('value')
    return min(1.0, max(0.0, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 1.0
def sub_done(g): return g['state'] in DONE or sub_value(g) <= 0.0
def sub_get(k, sg=None): return next((g for g in (subgoals() if sg is None else sg) if g['item'] == k), None)
def nx(g): return isinstance(g, dict) and g.get('exclusive') is False   # anyone may submit (no claims at the interface)
def _decl(g, k): _need(); return g[k] if k in g else DECL[k]
def hidden(g): return isinstance(g, dict) and _decl(g, 'judge') == 'hidden'   # no in-run value signal on this item
def open_item(g): return isinstance(g, dict) and _decl(g, 'delivery') == 'merge'   # the interface gates every delivery to it itself
def hidden_key(k, sg=None):   # an item key (a sub-goal id, or an ask as '#<id>') belongs to a judge-hidden sub-goal
    s = str(k)
    if s.startswith('#') and s[1:].isdigit():
        from . import board
        m = board.mem(int(s[1:])); s = m['sub'] if m else None
    return bool(s) and hidden(sub_get(s, sg))
def task_hidden(sg=None): sg = subgoals() if sg is None else sg; return bool(sg) and all(hidden(g) for g in sg)
def unknown_sub(k, sg): return f"error: unknown sub-goal {k!r} (this run has: {', '.join(g['item'] for g in sg) or 'no sub-goals'})"
def piloted(aid, sg=None):
    sg = subgoals() if sg is None else sg; mine = [g['item'] for g in sg if g.get('holder') == aid]
    if not mine and GW and time.time() - _sg['t'] > 1: refresh(); mine = [g['item'] for g in subgoals() if g.get('holder') == aid]
    return mine


def token(identity): return hmac.new(GW[1].encode(), identity.encode(), hashlib.sha256).hexdigest()
def api(identity, d, timeout=3600):
    r = urllib.request.Request(f'http://127.0.0.1:{GW[0]}/api', data=json.dumps(outbound(d)).encode(),
                               headers={'content-type': 'application/json', 'X-Agent': identity, 'X-Token': token(identity)})
    return inbound(json.load(urllib.request.urlopen(r, timeout=timeout)))
def admin(method, path, body=None, timeout=30):
    if not GW: return {'http': 0, 'error': 'this run has no task interface'}
    r = urllib.request.Request(f'http://127.0.0.1:{GW[0]}{path}', data=None if body is None else json.dumps(outbound(body)).encode(), method=method,
                               headers={'content-type': 'application/json', 'X-Admin': GW[1]})
    try: return inbound(json.load(urllib.request.urlopen(r, timeout=timeout)))
    except urllib.error.HTTPError as e: return {'http': e.code, 'error': f'HTTP {e.code}'}
    except Exception as e: return {'infra': True, 'error': f'task interface unreachable ({type(e).__name__})'}


class Req:   # one agent request through the pass-through
    def __init__(self, h, method, body):
        self.h, self.method, self.path, self.body, self.d, self.agent, self.cmd, self.item, self.state = h, method, h.path, body, None, None, '', '', {}
        if method != 'POST' or not h.path.startswith('/api'): return
        try: d = json.loads(body or b'{}')
        except Exception: return
        if not isinstance(d, dict): return
        self.d, self.cmd, self.item = d, str(d.get('cmd') or ''), str(d.get(wk('item')) or '')
        ag, tok = h.headers.get('X-Agent', ''), h.headers.get('X-Token', '')
        if ag and '@' not in ag and hmac.compare_digest(token(ag), tok or ''): self.agent = ag


class GwProxy(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def _reply(self, code, body, ctype='application/json'):
        try:
            self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
            self.end_headers(); self.wfile.write(body)
        except OSError: pass
    def _upstream(self, method, body):
        hdr = {k: v for k, v in self.headers.items() if k.lower() in ('content-type', 'x-agent', 'x-token', 'x-admin')}
        conn = http.client.HTTPConnection('127.0.0.1', int(GW[0]), timeout=5 * 3600)
        try:
            conn.request(method, self.path, body=body, headers=hdr); r = conn.getresponse()
            return r.status, r.read(), r.getheader('Content-Type') or 'application/json'
        except Exception as e: return 502, json.dumps({'error': f'gateway unreachable ({type(e).__name__}); retry in a minute'}).encode(), 'application/json'
        finally: conn.close()
    def _run(self, method, body=None):
        rq = Req(self, method, body)
        try:
            for hk in HOOKS:
                try: out = hk.pre(rq)
                except Exception as e:
                    out = None
                    with core.LOCK: core.log('error', where=f'{hk.__name__}.pre', agent=rq.agent, err=f'{type(e).__name__}: {e}'[:300])
                if out is not None: return self._reply(200, out if isinstance(out, bytes) else json.dumps(out).encode())
            if rq.cmd in ('claim', 'release') and rq.item:
                with GLK[rq.item]: code, data, ctype = self._upstream(method, body)
            else: code, data, ctype = self._upstream(method, body)
            for hk in HOOKS:
                try: data = hk.post(rq, code, data)
                except Exception as e:
                    with core.LOCK: core.log('error', where=f'{hk.__name__}.post', agent=rq.agent, err=f'{type(e).__name__}: {e}'[:300])
            self._reply(code, data, ctype)
        finally:
            for hk in HOOKS:
                try: hk.done(rq)
                except Exception: pass
    def do_GET(self): self._run('GET')
    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0); self._run('POST', self.rfile.read(n) if n else b'')
def serve_proxy(port):
    if not (port and GW): return
    px = core.Server(('127.0.0.1', port), GwProxy); threading.Thread(target=px.serve_forever, daemon=True).start()
