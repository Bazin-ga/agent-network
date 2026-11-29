"""netr core: constants, clock, lock, event log,
state, agents, news, text helpers, command dispatch, the netd's HTTP server, background loops. No configuration flags: every mechanism is on;
what differs between tasks follows the task interface's declaration per item (gateway.hidden: the judge is hidden; gateway.open_item:
the interface gates deliveries itself)."""
import collections, hashlib, hmac, json, os, pickle, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

C = dict(   # the run's constants (`--set key=value` overrides one); seconds unless named otherwise
    tick_s=5, staff_s=60, deal_win_s=900, lease_s=1200, lease_cap=2, pilot_idle_s=900, ask_lease_s=1200, ask_expire_s=3600,
    planners=3, propose_s=480, synth_s=300, ctx_tokens=200000, ctx_gap_s=900, live_window_s=1200, live_min_calls=3, live_api_k=5,
    rel_sim=0.55, rel_top=5, renew_t_s=720, renew_t_min_s=480, renew_t_max_s=1800, renew_grace_s=180, stint_min_s=120,
    stall_effort_s=1800, stall_writer_min_s=300, seat_gap_s=600, seat_mark_s=720, seat_marks_max=12, seat_round_max_s=1800,
    seat_stall_s=1800, pub_scan_s=45, half_life_s=2400,
    semantic=1, board=1, plan=1, seat=1, effort=1, dormancy=1)   # 0 = that mechanism does not run (ablations): semantic neighbourhood; items, claims,
                                                                   # dealing and stuck; opening plan; planner seat; effort stop; dormancy
def on(k): return bool(C[k]) and (k not in ('plan', 'seat', 'effort') or bool(C['board']))   # plan, seat and effort work on the board's items
A = None              # command-line arguments
NETDIR = FILEDIR = STATE_FILE = ''
SECRET = b''
LOCK = threading.RLock()
EVENTS = None
S = {}
T0 = 0.0
MAXIMIZE = True
clock = time.time     # replaced by the tests (a fake clock)
COMMANDS = {}         # command -> fn(aid, args) -> reply text
POSTS = {}            # path -> fn(aid, body) -> reply dict (the launcher's own requests: /ctx)
GONE = {'tool_add': 'error: the tool library is gone: share a tool as a finding with the file attached (`net post finding "<what it does>" --attach FILE`).',
        'tool_get': 'error: the tool library is gone: tools are findings with files (`net search`, then `net get <id>`).',
        'tool_list': 'error: the tool library is gone: tools are findings with files (`net search "<what you need>"`).',
        'queue': 'error: there are no queues in this network: `net view` offers the free items.',
        'verify': 'error: reader work is gone in this network: post what you check as a finding, or ask for it (`net ask`).',
        'probe': 'error: reader work is gone in this network: post what you measured as a finding.',
        'propose': 'error: reader work is gone in this network: put your version in the public area and post a finding about it.',
        'split': 'error: splits are gone in this network: ask for the part others can do (`net ask`).'}


def now(): return clock()
def log(ev, **kw): EVENTS.write(json.dumps({'t': round(now(), 2), 'ev': ev, **kw}, default=str) + '\n')
def command(*names):
    def reg(fn):
        for n in names: COMMANDS[n] = fn
        return fn
    return reg


def init(args, sets=(), home=None):
    """Paths, constants, state and event log (also used by the tests with a temporary home)."""
    global A, NETDIR, FILEDIR, STATE_FILE, SECRET, EVENTS, S, T0, MAXIMIZE
    A = args; home = home or args.home
    for kv in sets:
        k, v = kv.split('=', 1)
        if k not in C: raise SystemExit(f'--set {k}: not a constant of this network')
        C[k] = json.loads(v)
    NETDIR = f'{home}/kb/net'; FILEDIR = f'{NETDIR}/files'; STATE_FILE = f'{NETDIR}/state.pkl'
    os.makedirs(FILEDIR, exist_ok=True)
    SECRET = open(f'{NETDIR}/secret').read().strip().encode()
    if EVENTS: EVENTS.close()
    EVENTS = open(f'{NETDIR}/events.jsonl', 'a', buffering=1)
    MAXIMIZE = getattr(args, 'direction', 'max') == 'max'
    T0 = now(); S = {'agents': {}, 'news': {}, 'gate_order': [], 'held': {}}
    if os.path.exists(STATE_FILE): S = pickle.load(open(STATE_FILE, 'rb')); print('netd: restored state', flush=True)
    COMMANDS.clear(); POSTS.clear()
def save_state():
    tmp = STATE_FILE + '.tmp'; pickle.dump(S, open(tmp, 'wb')); os.replace(tmp, STATE_FILE)


def agent(aid):
    a = S['agents'].get(aid)
    if a is None:
        a = S['agents'][aid] = {'id': aid, 'doing': '', 'e_doing': None, 'touched': collections.deque(maxlen=20), 'views': 0}
    return a
def online_agents(): return [x for x, a in S['agents'].items() if a.get('released') and not a.get('sleeping')]
def is_online(x): a = S['agents'].get(x); return bool(a and a.get('released') and not a.get('sleeping'))
def news(aid, text):   # a line for aid's next `net` reply or view
    if aid and '@' not in str(aid): S['news'].setdefault(aid, []).append(text)
def pop_news(aid, via):
    N = S['news'].pop(aid, None) or []
    if N: log('w_news_shown', agent=aid, n=len(N), via=via)
    return N


# ------------------------------------------------------------- text helpers
def short(s, n=170): s = ' '.join(str(s).split()); return s if len(s) <= n else s[:n - 1] + '…'
def cut(s, cap): s = '' if s is None else str(s); return s if len(s) <= cap else s[:cap] + '… (cut)'
def one_line(s): return ' '.join(str(s or '').split())
def ago(t, now_): return f'{int((now_ - t) / 60)}m ago'
def hhmm(t): return time.strftime('%H:%M', time.gmtime(t)) + ' UTC'
def in_min(t, now_): return f"in {max(0, int(-(-(t - now_) // 60)))} min"
def ids_of(s): return [int(x) for x in re.findall(r'\d+', str(s or ''))]
def put_extra(out, extra): L = out.split('\n'); L[0] = L[0] + ' ' + extra; return '\n'.join(L)


# ------------------------------------------------------------- dispatch and the server
def handle(aid, cmd, args):
    """One `net` command; the item file not yet received and the agent's news are appended (not to view / sleep / help / inbox)."""
    from . import board
    a0 = S['agents'].get(aid)
    if a0 and a0.get('sleeping') and cmd in ('view', 'doing', 'take', 'claim'):   # it kept working: the dormancy is cancelled
        a0['sleeping'] = a0['asleep_t'] = None; log('sleep_cancelled', agent=aid, cmd=cmd)
    fn = COMMANDS.get(cmd)
    out = fn(aid, args) if fn else GONE.get(cmd, f'error: unknown command {cmd} (`net help` lists them)')
    if cmd not in ('view', 'sleep', 'help', 'inbox') and isinstance(out, str) and not out.startswith('{') and aid in S['agents']:
        with LOCK: sent = board.deliver_files(aid, now(), f'net {cmd}'); N = pop_news(aid, f'net {cmd}')
        if sent: out += '\n\n' + '\n\n'.join(sent)
        if N: out += '\n' + '\n'.join(N)
    return out
def authorized(aid, tok): return bool(aid) and hmac.compare_digest(hmac.new(SECRET, aid.encode(), hashlib.sha256).hexdigest(), tok or '')


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def do_POST(self):
        from . import deal
        n = int(self.headers.get('Content-Length') or 0); body = json.loads(self.rfile.read(n) or b'{}')
        aid, tok = self.headers.get('X-Net-Agent', ''), self.headers.get('X-Net-Token', '')
        if not authorized(aid, tok): out, code = {'text': 'error: not authorized'}, 403
        elif self.path.startswith('/gate'):
            with LOCK: ok = deal.gate(aid)
            out, code = {'ok': ok, 'wave': 0}, 200
        else:
            try: out, code = (POSTS[self.path](aid, body) if self.path in POSTS else {'text': handle(aid, body.get('cmd', ''), body.get('args') or {})}), 200
            except Exception as e:
                out, code = {'text': f'error: {type(e).__name__}: {e}', 'ok': False}, 500; log('error', where=self.path, agent=aid, cmd=body.get('cmd'), err=str(e)[:300])
        b = json.dumps(out).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b)))
        self.end_headers(); self.wfile.write(b)


def every(seconds, fn, name):   # a background loop of its own; none in the unit tests
    if getattr(A, 'threads', True) is False: return
    def loop():
        while True:
            time.sleep(seconds)
            try: fn()
            except Exception as e:
                with LOCK: log('bg_error', err=f'{name}: {type(e).__name__}: {e}'[:300])
    threading.Thread(target=loop, daemon=True, name=name).start()
class Server(ThreadingHTTPServer): daemon_threads = True
def serve(port): Server(('127.0.0.1', port), H).serve_forever()
