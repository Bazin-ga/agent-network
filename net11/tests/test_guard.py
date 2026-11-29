"""test_guard (2026-11-19, clean-prep): the network that ARCH net12 runs is task-agnostic. The owner's rule: no benchmark name and no task term
anywhere in the network -- not in code, comments, examples or texts. Task knowledge belongs to the task side: the gateways (each describes its
own fields in its /state reply, net11/gateway.py translates), svc.sh / launch.sh, the task templates (task yaml, README, seed files).
Fails if a BANNED word appears in any file the net12 ARCH uses:
  - its role prompt and its heartbeats (archs.py's net12 entry),
  - `net help` exactly as an agent of a net12 run sees it (the CLI's own text + the netd's help lines),
  - the source of every module a net12 netd imports (net11/*.py and the coral-exp modules they import, e.g. openidx.py).
EXCEPTION, 'pilot': an ordinary English word (the agent that steers an item). The configuration key pilot_idle_s and the texts older ARCHs show
must stay byte-identical (config.build, scripted sessions), so it stays in shared code; but the interface's field of that name is read only as
'holder': a quoted 'pilot' (a key) must not appear in the modules.
Also checked: the modules hold no task interface's field names as keys, and net12's configuration names no task.
2026-11-19 (ctxrot-prep): also the launcher's helper for net12's fresh context for a new item (coral-exp/ctxrot.py) and its two prompts."""
import http.server, json, os, re, subprocess, sys, threading, unittest
from harness import Harness
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))   # coral-exp (or a staged copy of it)
_A = {'__name__': 'archs_for_guard', '__file__': os.path.join(ROOT, 'archs.py')}   # the ARCH table, read without importing it as a module
exec(compile(open(_A['__file__']).read(), _A['__file__'], 'exec'), _A)
class archs: get = staticmethod(_A['get'])

BANNED = re.compile(r'\b(algotune|arc-agi(?:-\d+)?|arc3|arc|arcgw|algogw|scigw|scicode|programbench|swe-?bench|games?|levels?|win_levels|'
                    r'frames?|speed-?ups?)\b', re.I)
FIELD_KEY = re.compile(r"""['"]pilot['"]""")   # the interface's holder field as a key


def hits(text, where):
    return [f"{where}:{i}: {m.group(0)!r} in {line.strip()[:120]!r}" for i, line in enumerate(text.splitlines(), 1) for m in BANNED.finditer(line)]


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Harness(name='net12', mode='pilot', tasks=('t1', 't2', 't3'), count=4)
        cls.help_reply = cls.h.net('a1', 'help')
    @classmethod
    def tearDownClass(cls): cls.h.close()

    def test_prompt_and_heartbeats(self):
        a = archs.get('net12'); files = [a['prompt']] + [x['prompt'] for x in a['heartbeats']]
        self.assertEqual(len(files), 3)
        bad = sum((hits(open(os.path.join(ROOT, f)).read(), f) for f in files), [])
        self.assertEqual(bad, [], '\n'.join(bad))

    def test_cli_help(self):   # the CLI's help with the netd's help lines, as `net help` prints it in a net12 run
        reply = self.help_reply
        class Hd(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                b = json.dumps({'text': reply if d['cmd'] == 'help' else 'error: unknown'}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Hd); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            env = {'PATH': '/usr/bin:/bin', 'NET_URL': f'http://127.0.0.1:{srv.server_address[1]}', 'NET_AGENT': 'a1', 'NET_TOKEN': 't'}
            out = subprocess.run([sys.executable, '-I', os.path.join(ROOT, archs.get('net12')['cli']), 'help'], capture_output=True, text=True, env=env, timeout=60).stdout
        finally: srv.shutdown()
        self.assertIn('net keep <item>', out); self.assertIn('net plan', out)   # it is net12's help (the netd's lines are in it)
        bad = hits(out, 'net help')
        self.assertEqual(bad, [], '\n'.join(bad))

    def test_modules(self):   # every module of the repository a net12 netd has imported (the harness started one in-process)
        mods = sorted({os.path.realpath(m.__file__) for m in list(sys.modules.values()) if getattr(m, '__file__', None)
                       and os.path.realpath(m.__file__).startswith(ROOT + os.sep) and os.sep + 'tests' + os.sep not in os.path.realpath(m.__file__)})
        rel = [os.path.relpath(p, ROOT) for p in mods]
        for need in ('net11/netd11.py', 'net11/gateway.py', 'net11/leases.py', 'net11/staffing.py', 'net11/effort.py', 'net11/renew.py', 'net11/plan.py', 'net11/ctxmark.py', 'openidx.py'):
            self.assertIn(need, rel)
        from net11 import netd11
        self.assertTrue({m.__name__ for m in netd11.MODULES} <= {'net11.' + os.path.basename(p)[:-3] for p in rel})
        bad, keys = [], []
        for p, r in zip(mods, rel):
            src = open(p).read(); bad += hits(src, r)
            keys += [f'{r}:{i}' for i, line in enumerate(src.splitlines(), 1) if FIELD_KEY.search(line)]
        self.assertEqual(bad, [], '\n'.join(bad)); self.assertEqual(keys, [], 'the holder field read under its interface name: ' + ', '.join(keys))

    def test_launcher_new_item(self):   # (ctxrot-prep, 2026-11-19) net12's fresh context for a new item: the launcher's helper and its two prompts
        files = ['ctxrot.py', 'prompts/rotate_handoff_item.md', 'prompts/rotate_fresh_item.md']
        bad = sum((hits(open(os.path.join(ROOT, f)).read(), f) for f in files), [])
        self.assertEqual(bad, [], '\n'.join(bad))
        from net11 import ctxmark; self.assertTrue(ctxmark.DIR)   # on in net12 (its module is scanned by test_modules)

    def test_config(self):
        from net11 import config
        c = config.build('net12'); self.assertEqual(hits(json.dumps(c), 'config net12'), [])

    def test_banned_list_bites(self):   # the guard itself: it catches what it must, and passes the words it allows
        for s in ('ARC-AGI-3', 'AlgoTune', 'a game', 'GAMES', 'level 3', 'win_levels', 'frames/x', 'speedup', 'speed-up', 'SciCode', 'ProgramBench', 'arcgw', 'algogw'):
            self.assertTrue(BANNED.search(s), s)
        for s in ('search', 'framework', 'the pilot of t1', 'piloted', 'archs.py', 'gamete', 'progress', 'items'):
            self.assertIsNone(BANNED.search(s), s)


if __name__ == '__main__': unittest.main()
