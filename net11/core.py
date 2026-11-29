"""net11 core: configuration, clock, lock, event log, state, agents, news, text helpers, command dispatch, the netd's HTTP server.
Every mechanism lives in its own module (see net11-design.md); this module only holds what all of them share."""
import collections, hashlib, hmac, json, os, pickle, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

A = None              # command-line arguments (netd11.py)
C = {}                # the ARCH's configuration (config.py), after --set overrides
NETDIR = FILEDIR = TOOLDIR = STATE_FILE = ''
SECRET = b''
LOCK = threading.RLock()
EVENTS = None
S = {}
T0 = 0.0
MAXIMIZE = True
clock = time.time     # replaced by the tests (a fake clock)
COMMANDS = {}         # command -> fn(aid, args) -> reply text
REMOVED = {           # removed commands answer with what to do instead (nothing is stored)
    'claim': "error: `net claim` is gone in this network. To get work done by others use `net ask`; to do another agent's ask, `net take <id>`.",
    'mention': ("error: `net mention` is gone in this network: post a finding instead (--uses <id> for what it builds on). If another agent's "
                'finding is wrong, post a finding with --refutes <id> --attempt <hash>: the network notifies everyone who used it, and its author.'),
    'confirm': ('error: fact confirmations are gone in this network: there is one post type, finding. If you relied on a finding, cite it with '
                '--uses <id>; if it is wrong, --refutes <id> --attempt <hash>.'),
    'lineages': 'error: `net lineages` is not part of this network.',
    'rate': ('error: `net rate` no longer exists in this network. What you learned about a piece of work goes into the sub-goal file '
             '(`net file <sub> --set`) or your handoff note (`net release <sub> "<note>"`).'),
    'commit': ('error: `net commit` is replaced by write leases in this network: `net take <item>` takes a free item as your write lease (one '
               'writer per item; your judged deliveries renew it), `net release <sub> "<note>"` gives it back, `net queue <item>` queues for '
               'one somebody writes. To help on an item somebody writes: `net verify`, `net probe`, `net propose`, `net split` (see `net help`).')}
MODULES = []          # the loaded mechanism modules, in load order (netd11.py)
POSTS = {}            # path -> fn(aid, body) -> reply dict: a launcher's own request a mechanism serves (ctxmark.py: /ctx); none unless one registers


def now(): return clock()
def on(key): return bool(C.get(key))
def log(ev, **kw): EVENTS.write(json.dumps({'t': round(now(), 2), 'ev': ev, **kw}, default=str) + '\n')
def command(*names):
    def reg(fn):
        for n in names: COMMANDS[n] = fn
        return fn
    return reg


def init(args, config, home=None):
    """Set up the run's paths, state and event log (also used by the tests with a temporary home)."""
    global A, C, NETDIR, FILEDIR, TOOLDIR, STATE_FILE, SECRET, EVENTS, S, T0, MAXIMIZE
    A, C = args, dict(config)
    home = home or args.home
    NETDIR = f'{home}/kb/net'; TOOLDIR = f'{NETDIR}/tools'; FILEDIR = f'{NETDIR}/files'; STATE_FILE = f'{NETDIR}/state.pkl'
    for d in (TOOLDIR, FILEDIR): os.makedirs(d, exist_ok=True)
    SECRET = open(f'{NETDIR}/secret').read().strip().encode()
    if EVENTS: EVENTS.close()
    EVENTS = open(f'{NETDIR}/events.jsonl', 'a', buffering=1)
    MAXIMIZE = getattr(args, 'direction', 'max') == 'max'
    T0 = now()
    S = {'agents': {}, 'news': {}, 'gate_order': [], 'held': {}}
    if os.path.exists(STATE_FILE):
        S = pickle.load(open(STATE_FILE, 'rb')); S.setdefault('news', {}); print('netd11: restored state', flush=True)
    COMMANDS.clear(); POSTS.clear()


def save_state():
    tmp = STATE_FILE + '.tmp'; pickle.dump(S, open(tmp, 'wb')); os.replace(tmp, STATE_FILE)


def agent(aid):
    a = S['agents'].get(aid)
    if a is None:
        a = S['agents'][aid] = {'id': aid, 'doing': '', 'need': '', 'offer': '', 'e_doing': None, 'e_need': None, 'e_offer': None,
                                'touched': collections.deque(maxlen=20), 'best': None, 'evals': 0, 'done': 0, 'pending': [], 'views': 0}
    return a
def online_agents(): return [x for x, a in S['agents'].items() if a.get('released') and not a.get('sleeping')]
def is_online(x): a = S['agents'].get(x); return bool(a and a.get('released') and not a.get('sleeping'))
def news(aid, text):   # a line for aid's next `net` reply or view (handovers, leases ended, re-checks, cases, splits ...)
    if aid and '@' not in str(aid): S['news'].setdefault(aid, []).append(text)
def pop_news(aid, via):
    N = S['news'].pop(aid, None) or []
    if N: log('w_news_shown', agent=aid, n=len(N), via=via)
    return N


# ------------------------------------------------------------- text helpers
CUT_MARK = '… (cut)'
def short(s, n=170): s = ' '.join(str(s).split()); return s if len(s) <= n else s[:n - 1] + '…'
def cut(s, cap): s = '' if s is None else str(s); return s if len(s) <= cap else s[:cap] + CUT_MARK
def one_line(s): return ' '.join(str(s or '').split())
def ago(t, now_): return f'{int((now_ - t) / 60)}m ago'
def hhmm(t): return time.strftime('%H:%M', time.gmtime(t)) + ' UTC'
def in_min(t, now_): return f"in {max(0, int(-(-(t - now_) // 60)))} min"
def ids_of(s): return [int(x) for x in re.findall(r'\d+', str(s or ''))]
def put_extra(out, extra): L = out.split('\n'); L[0] = L[0] + ' ' + extra; return '\n'.join(L)   # one more sentence on the first line
def fmt_c(c): return '—' if c is None else (f'{c:.3f}' if MAXIMIZE else f'{int(c):,}')
def better(a, b): return (a > b) if MAXIMIZE else (a < b)


# ------------------------------------------------------------- dispatch
def handle(aid, cmd, args):
    """One `net` command: the module's handler; then the sub-goal file block not yet received and the agent's news are appended
    (not to `view` / `sleep`, not to JSON replies)."""
    from . import files
    a0 = S['agents'].get(aid)
    if a0 and a0.get('sleeping') and cmd in ('view', 'doing', 'take'):   # it kept working: the dormancy is cancelled
        a0['sleeping'] = a0['asleep_t'] = None; log('sleep_cancelled', agent=aid, cmd=cmd)
    fn = COMMANDS.get(cmd)
    out = REMOVED[cmd] if cmd in REMOVED else fn(aid, args) if fn else f'error: unknown command {cmd}'
    if cmd not in ('view', 'sleep', 'help') and isinstance(out, str) and not out.startswith('{') and aid in S['agents']:
        with LOCK:
            sent = files.deliver(aid, now(), f'net {cmd}'); N = pop_news(aid, f'net {cmd}')
        if sent: out += '\n\n' + '\n\n'.join(s[1] for s in sent)
        if N: out += '\n' + '\n'.join(N)
    return out


def authorized(aid, tok): return bool(aid) and hmac.compare_digest(hmac.new(SECRET, aid.encode(), hashlib.sha256).hexdigest(), tok or '')


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def do_POST(self):
        from . import staffing
        n = int(self.headers.get('Content-Length') or 0); body = json.loads(self.rfile.read(n) or b'{}')
        aid, tok = self.headers.get('X-Net-Agent', ''), self.headers.get('X-Net-Token', '')
        if not authorized(aid, tok): out, code = {'text': 'error: not authorized'}, 403
        elif self.path.startswith('/gate'):
            with LOCK: ok = staffing.gate(aid)
            out, code = {'ok': ok, 'wave': 0}, 200
        elif self.path in POSTS:
            try: out, code = POSTS[self.path](aid, body), 200
            except Exception as e:
                out, code = {'ok': False, 'error': f'{type(e).__name__}: {e}'[:300]}, 500; log('error', where=self.path, agent=aid, err=str(e)[:300])
        else:
            try: out, code = {'text': handle(aid, body.get('cmd', ''), body.get('args') or {})}, 200
            except Exception as e:
                out, code = {'text': f'error: {type(e).__name__}: {e}'}, 500; log('error', agent=aid, cmd=body.get('cmd'), err=str(e)[:300])
        b = json.dumps(out).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b)))
        self.end_headers(); self.wfile.write(b)


def every(seconds, fn, name, first=False):   # a background loop of its own (a slow call never delays another); none in the unit tests
    if getattr(A, 'threads', True) is False: return
    def loop():
        if not first: time.sleep(seconds() if callable(seconds) else seconds)
        while True:
            try: fn()
            except Exception as e:
                with LOCK: log('bg_error', err=f'{name}: {type(e).__name__}: {e}'[:300])
            time.sleep(seconds() if callable(seconds) else seconds)
    threading.Thread(target=loop, daemon=True, name=name).start()


class Server(ThreadingHTTPServer): daemon_threads = True
def serve(port): Server(('127.0.0.1', port), H).serve_forever()
