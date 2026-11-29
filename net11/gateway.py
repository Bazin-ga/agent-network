"""The task interface (the run's gateway, whatever task it serves): its state, identity-signed and admin requests, and the agents'
pass-through (svc.sh bridges the agents' gateway socket here for gw_proxy ARCHs). Mechanisms observe or answer requests through
HOOKS (pre: a reply instead of forwarding; post: the reply after forwarding; done: cleanup); everything else passes unchanged.

THE BOUNDARY. The network knows no task. Every module uses only the network's own NEUTRAL names for the interface's data:
  items         the list of sub-goal summaries in the interface's state
  item          a sub-goal's id (in summaries, replies and requests)
  progress      a sub-goal's progress count (it rises when the sub-goal progresses: an accepted improvement)
  progress_max  the count at which the sub-goal is complete (None: open-ended)
  holder        the agent the interface names as the sub-goal's current holder (exclusive interfaces)
  metric        the measured result of an accepted version (refutes and re-checks show it)
The interface describes itself: its /state reply carries 'interface' = its own name for each neutral name it uses (a missing one: the
interface uses the neutral name itself), plus 'unit' (how the metric is displayed after its number; default none), 'done' (the states in
which a sub-goal can no longer be worked on) and 'sep' (requests may name an item with a suffix after this separator, e.g. a version of
it). This module translates at the boundary, in both directions: summaries and replies come in under the neutral names (inbound), requests
go out under the interface's names (outbound). Records and events that copy the interface's own data label it as the interface does
(wk): their readers see the interface's names, as before, and so does every view line that shows such a field (its name, the unit)."""
import collections, hashlib, hmac, http.client, json, math, os, threading, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler
from . import core

GW = None                      # (port, secret) or None (a run without a task interface)
NAMES = ('items', 'item', 'progress', 'progress_max', 'holder', 'metric')   # the network's neutral names for the interface's data
WIRE = {}                      # neutral name -> the interface's own name (its declaration); absent: the neutral name itself
DECL = {'unit': '', 'sep': None, 'loaded': False}
DONE = ('DONE',)               # the states in which a sub-goal can no longer be worked on (the interface's 'done')
_sg = {'t': 0.0, 'v': []}
PROJECT = []                   # fn(list of summaries) -> list: views of the state a mechanism adds (the netd's own leases)
HOOKS = []                     # pass-through hooks, in order
GLK = collections.defaultdict(threading.Lock)   # per sub-goal: claim / release never interleave with the netd's own claims


def init(home):   # the run's task interface: RUN/gw/{port,secret} (launch.sh writes them before the services start)
    global GW
    GW = None; _sg.update(t=0.0, v=[]); PROJECT.clear(); HOOKS.clear(); declare(None); DECL['loaded'] = False
    if os.path.exists(f'{home}/gw/port') and os.path.exists(f'{home}/gw/secret'):
        GW = (open(f'{home}/gw/port').read().strip(), open(f'{home}/gw/secret').read().strip())


# ------------------------------------------------------------- the interface's names (its own declaration) and the translation
def declare(d):   # the interface's self-description ('interface' in its /state reply); None / {}: the neutral names, nothing done
    global WIRE, DONE   # each name is rebound whole (never emptied in place): a request translated meanwhile sees the old or the new map
    d = d if isinstance(d, dict) else {}
    w = {n: str(d[n]) for n in NAMES if isinstance(d.get(n), str) and d[n]}
    done = tuple(d['done']) if isinstance(d.get('done'), list) and d['done'] else ('DONE',)
    if w != WIRE: WIRE = w
    if done != DONE: DONE = done
    DECL['unit'] = str(d.get('unit') or ''); DECL['sep'] = d.get('sep') or None; DECL['loaded'] = True
def _need():   # the declaration arrives with the interface's state: fetch it once if no state was read yet
    if GW and not DECL['loaded']: raw()
def wk(n): _need(); return WIRE.get(n, n)   # the interface's own name for neutral name n
def unit(): _need(); return DECL['unit']   # the metric's display unit ('' = none)
def base(x):   # the item a request names (its id up to the interface's separator, if it declares one)
    _need(); s = DECL['sep']; return x.split(s)[0] if s else x
def _ren(x, m):   # keys renamed at any depth (values unchanged, key order kept)
    if isinstance(x, dict): return {m.get(k, k): _ren(v, m) for k, v in x.items()}
    if isinstance(x, list): return [_ren(v, m) for v in x]
    return x
def inbound(x):   # the interface's data under the network's neutral names
    m = {w: n for n, w in WIRE.items() if w != n}; return _ren(x, m) if m else x
def outbound(x):   # the network's data under the interface's names (requests, replies the network gives in the interface's place)
    _need(); m = {n: w for n, w in WIRE.items() if w != n}; return _ren(x, m) if m else x
def wire(**kw): return {wk(k): v for k, v in kw.items()}   # keyword fields of a record / event under the interface's names


def refresh(): _sg['t'] = 0.0
def raw():   # the gateway's summaries (cached 10 s); a judgment made as '<author>@<sub-goal>' has no holder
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
def sub_value(g):   # V(sub): the gateway's generic 'value' (share of the sub-goal's worth still to be won), 1.0 if absent
    v = (g or {}).get('value')
    return min(1.0, max(0.0, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 1.0
def sub_done(g): return g['state'] in DONE or sub_value(g) <= 0.0
def sub_get(k, sg=None): return next((g for g in (subgoals() if sg is None else sg) if g['item'] == k), None)
def nx(g): return isinstance(g, dict) and g.get('exclusive') is False   # the interface says: anyone may submit (no claims)
def unknown_sub(k, sg): return f"error: unknown sub-goal {k!r} (this run has: {', '.join(g['item'] for g in sg) or 'no sub-goals'})"
def piloted(aid, sg=None):   # the sub-goals the interface names aid the holder of now; one forced refresh if the cache says none
    sg = subgoals() if sg is None else sg; mine = [g['item'] for g in sg if g.get('holder') == aid]
    if not mine and GW and time.time() - _sg['t'] > 1: refresh(); mine = [g['item'] for g in subgoals() if g.get('holder') == aid]
    return mine


def token(identity): return hmac.new(GW[1].encode(), identity.encode(), hashlib.sha256).hexdigest()
def api(identity, d, timeout=3600):   # the real gateway as any identity (the netd holds the run's gateway secret); neutral names both ways
    r = urllib.request.Request(f'http://127.0.0.1:{GW[0]}/api', data=json.dumps(outbound(d)).encode(),
                               headers={'content-type': 'application/json', 'X-Agent': identity, 'X-Token': token(identity)})
    return inbound(json.load(urllib.request.urlopen(r, timeout=timeout)))
def admin(method, path, body=None, timeout=30):   # an ADMIN request; {'http': code} when the interface has no such hook; neutral names both ways
    if not GW: return {'http': 0, 'error': 'this run has no task interface'}
    r = urllib.request.Request(f'http://127.0.0.1:{GW[0]}{path}', data=None if body is None else json.dumps(outbound(body)).encode(), method=method,
                               headers={'content-type': 'application/json', 'X-Admin': GW[1]})
    try: return inbound(json.load(urllib.request.urlopen(r, timeout=timeout)))
    except urllib.error.HTTPError as e: return {'http': e.code, 'error': f'HTTP {e.code}'}
    except Exception as e: return {'infra': True, 'error': f'task interface unreachable ({type(e).__name__})'}
def quote(s): return urllib.parse.quote(s)
def query(n, v): return f'{wk(n)}={quote(v)}'   # one query parameter of an admin path, under the interface's name


# ------------------------------------------------------------- the pass-through
class Req:   # one agent request through the pass-through (.item: the item it names, as the interface's request names it)
    def __init__(self, h, method, body):
        self.h, self.method, self.path, self.body, self.d, self.agent, self.cmd, self.item = h, method, h.path, body, None, None, '', ''
        self.state = {}   # per-request notes of the hooks
        if method != 'POST' or not h.path.startswith('/api'): return
        try: d = json.loads(body or b'{}')
        except Exception: return
        if not isinstance(d, dict): return
        self.d, self.cmd, self.item = d, str(d.get('cmd') or ''), str(d.get(wk('item')) or '')   # d: the request as sent (the interface's names)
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
                pre = getattr(hk, 'pre', None)
                try: out = pre(rq) if pre else None
                except Exception as e:
                    out = None
                    with core.LOCK: core.log('error', where=f'{hk.__name__}.pre', agent=rq.agent, err=f'{type(e).__name__}: {e}'[:300])
                if out is not None: return self._reply(200, out if isinstance(out, bytes) else json.dumps(out).encode())
            if rq.cmd in ('claim', 'release') and rq.item:
                with GLK[rq.item]: code, data, ctype = self._upstream(method, body)
            else: code, data, ctype = self._upstream(method, body)
            for hk in HOOKS:
                post = getattr(hk, 'post', None)
                if post is None: continue
                try: data = post(rq, code, data)
                except Exception as e:
                    with core.LOCK: core.log('error', where=f'{hk.__name__}.post', agent=rq.agent, err=f'{type(e).__name__}: {e}'[:300])
            self._reply(code, data, ctype)
        finally:
            for hk in HOOKS:
                done = getattr(hk, 'done', None)
                if done:
                    try: done(rq)
                    except Exception: pass
    def do_GET(self): self._run('GET')
    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0); self._run('POST', self.rfile.read(n) if n else b'')


def serve_proxy(port):
    if not (port and GW): return
    px = core.Server(('127.0.0.1', port), GwProxy); threading.Thread(target=px.serve_forever, daemon=True).start()
